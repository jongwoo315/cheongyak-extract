"""OpenAI Responses API 호출. 같은 프롬프트는 data/llm/에 캐시해 API를 다시 부르지 않는다."""

import hashlib
import json
import os
from pathlib import Path

import openai
from openai.types.responses import Response

from cheongyak_extract.errors import BadResponse, ContextExceeded
from cheongyak_extract.extract.field_set import EIGHT_FIELDS
from cheongyak_extract.models import TokenUsage
from cheongyak_extract.utils.text import is_blank

DEFAULT_MODEL = "gpt-5.4-mini"
# API가 입력을 거의 읽지 않고 completed를 돌려주는 일이 있다(25만 자 프롬프트에 입력 토큰 590,
# 8필드 전부 null). 토큰 하나에 글자가 20자를 넘으면 비정상이다(한국어는 1~2자).
# 그 응답은 캐시하지 않고 다시 부른다.
MAX_CHARS_PER_TOKEN = 20
MAX_ATTEMPTS = 3


class LlmAsk:
    """프롬프트를 주면 응답 JSON 문자열을 돌려주는 객체(models.Ask).

    Attributes:
        model: 부르는 모델 이름.
        last_usage: 마지막으로 물은 프롬프트의 토큰 수. 캐시에서 읽었어도 처음 잰 수를 쓴다.
    """

    def __init__(
        self,
        model: str,
        cache_dir: Path,
        client: openai.OpenAI | None = None,
        schema: dict = EIGHT_FIELDS.schema,
    ) -> None:
        """호출에 쓸 것을 받아 둔다.

        Args:
            model: 부를 모델 이름.
            cache_dir: 응답을 저장할 폴더.
            client: OpenAI 클라이언트. 안 주면 캐시에 없는 프롬프트를 처음 물을 때 만든다.
            schema: 응답이 따라야 할 JSON schema.
        """
        self.model = model
        self.last_usage: TokenUsage | None = None
        self._cache_dir = cache_dir
        self._client = client
        self._schema = schema

    def __call__(self, prompt: str) -> str:
        """프롬프트를 묻고 응답 본문을 돌려준다.

        Args:
            prompt: LLM에 보낼 글.

        Returns:
            응답 JSON 문자열.

        Raises:
            ContextExceeded: 프롬프트가 모델 컨텍스트 한도를 넘었을 때.
            BadResponse: 응답이 끝나지 않았거나, 비어 있거나, 입력을 읽지 않았을 때.
        """
        cache_path = self._build_cache_path(prompt)
        # 캐시 적중에는 클라이언트(와 API 키)가 필요 없다
        if (cached_reply := self._read_cache(cache_path, prompt)) is not None:
            return cached_reply
        response = self._request_until_input_is_read(prompt)
        if is_blank(response.output_text):  # 거부(refusal)는 completed인데 본문이 비어 있다
            raise BadResponse("응답 본문이 비어 있음")
        self.last_usage = TokenUsage(response.usage.input_tokens, response.usage.output_tokens)
        self._write_cache(cache_path, response.output_text, self.last_usage)
        return response.output_text

    def _build_cache_path(self, prompt: str) -> Path:
        key = hashlib.sha256(f"{self.model}\n{prompt}".encode()).hexdigest()
        return self._cache_dir / f"{key}.json"

    def _read_cache(self, path: Path, prompt: str) -> str | None:
        """저장된 응답을 읽고 last_usage를 채운다. 없거나 깨졌으면 None(다시 부른다)."""
        if not path.exists():
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            usage = TokenUsage(entry["input_tokens"], entry["output_tokens"])
            reply = entry["response"]
            # 입력을 읽지 않은 응답(2578542 전에 캐시된 것)은 재생하지 않는다
            if not isinstance(reply, str) or not _has_read_input(usage.input_tokens, prompt):
                return None
        except (ValueError, KeyError, TypeError):
            return None
        self.last_usage = usage
        return reply

    def _write_cache(self, path: Path, reply: str, usage: TokenUsage) -> None:
        entry = {
            "response": reply,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
        }
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_suffix(".tmp")  # 쓰다 끊겨도 잘린 캐시가 남지 않게 한다
        temporary_path.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary_path, path)

    def _request_until_input_is_read(self, prompt: str) -> Response:
        """입력을 읽은 응답이 올 때까지 MAX_ATTEMPTS번 부른다."""
        for _ in range(MAX_ATTEMPTS):
            response = self._request_reply(prompt)
            status = getattr(response, "status", "completed")
            if status != "completed":  # 잘린 응답을 캐시하면 같은 실패가 계속 재생된다
                raise BadResponse(f"응답이 끝나지 않음: {status}{_explain_failure(response)}")
            if _has_read_input(response.usage.input_tokens, prompt):
                return response
        raise BadResponse(
            f"입력 토큰이 {response.usage.input_tokens}개뿐이다(프롬프트 {len(prompt)}자): "
            f"{MAX_ATTEMPTS}번 불렀지만 입력을 읽지 않은 응답이다"
        )

    def _request_reply(self, prompt: str) -> Response:
        """API를 한 번 부른다. 컨텍스트 한도 오류만 ContextExceeded로 바꾼다."""
        if self._client is None:
            self._client = openai.OpenAI()
        output_format = {
            "type": "json_schema",
            "name": "extraction",
            "schema": self._schema,
            "strict": True,
        }
        try:
            return self._client.responses.create(
                model=self.model, input=prompt, text={"format": output_format}
            )
        except openai.BadRequestError as error:
            if error.code == "context_length_exceeded":
                raise ContextExceeded(str(error)) from error
            raise


def read_model_name() -> str:
    """환경변수 OPENAI_EXTRACT_MODEL에서 모델 이름을 읽는다. 없으면 DEFAULT_MODEL."""
    return os.environ.get("OPENAI_EXTRACT_MODEL") or DEFAULT_MODEL


def _has_read_input(input_tokens: int, prompt: str) -> bool:
    """입력 토큰 수가 프롬프트 길이에 견줘 정상이면 True."""
    return input_tokens * MAX_CHARS_PER_TOKEN >= len(prompt)


def _explain_failure(response: Response) -> str:
    """끝나지 않은 응답에 적힌 이유를 괄호로 묶는다. 없으면 빈 문자열."""
    reason = getattr(response, "error", None) or getattr(response, "incomplete_details", None)
    return f" ({reason})" if reason else ""
