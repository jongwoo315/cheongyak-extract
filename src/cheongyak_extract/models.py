"""여러 단계가 주고받는 타입."""

from collections.abc import Callable
from dataclasses import dataclass

from cheongyak_extract.utils.text import is_blank

Ask = Callable[[str], str]  # 프롬프트 -> 응답 JSON 문자열


@dataclass(frozen=True)
class Extraction:
    """필드 하나에서 뽑은 값과 그 근거. 값이 없으면 셋 다 비어 있다.

    Attributes:
        value: 뽑은 값.
        evidence: 값이 적힌 공고문 문장.
        page: 근거가 있는 쪽 번호. 1부터 센다.

    Raises:
        ValueError: 값과 근거 중 한쪽만 있거나 쪽 번호가 1보다 작을 때.
    """

    value: str | None
    evidence: str | None
    page: int | None

    def __post_init__(self) -> None:
        if is_blank(self.value):
            if not is_blank(self.evidence) or self.page is not None:
                raise ValueError("값이 없는데 근거나 쪽이 있다")
        elif is_blank(self.evidence) or self.page is None:
            raise ValueError("값이 있는데 근거나 쪽이 없다")
        elif self.page < 1:
            raise ValueError(f"쪽은 1부터다: {self.page}")


EMPTY_EXTRACTION = Extraction(None, None, None)


@dataclass(frozen=True)
class ExtractionResult:
    """공고 하나에서 뽑은 결과.

    Attributes:
        fields: 필드 이름 -> 뽑은 값.
        blank_reasons: 비운 필드 이름 -> 비운 이유. LLM이 스스로 비운 칸도 들어 있다.
    """

    fields: dict[str, Extraction]
    blank_reasons: dict[str, str]


@dataclass(frozen=True)
class TokenUsage:
    """LLM 호출 한 번의 토큰 수."""

    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class SkippedNotice:
    """건너뛴 공고와 그 이유."""

    pbno: str
    reason: str
