"""LLM에 공고문을 주고 필드를 뽑는다. 근거를 못 찾는 값은 비운다."""

import json

from cheongyak_extract.extract.field_set import EIGHT_FIELDS, FieldSet
from cheongyak_extract.extract.grounding import contains_ignoring_whitespace, is_grounded
from cheongyak_extract.models import (
    EMPTY_EXTRACTION,
    Ask,
    Extraction,
    ExtractionResult,
    TokenUsage,
)
from cheongyak_extract.utils.text import is_blank

# 값을 비운 이유. 설계 문서(#147) §코드가 거르는 규칙 5개 + 응답 모양 오류
NO_VALUE = "값이 비어 있음"  # 규칙 1
NO_EVIDENCE = "근거 문장이나 쪽 번호가 없음"  # 규칙 2
BAD_PAGE = "쪽 번호가 범위 밖"  # 규칙 3
NOT_IN_PAGE = "근거 문장이 그 쪽에 없음"  # 규칙 4 (A안·B안)
VALUE_NOT_IN_EVIDENCE = "값이 근거 문장 안에 없음"  # B안의 추가 조건
NEITHER_IN_PAGE = "근거 문장도 값도 그 쪽에 없음"  # 규칙 4 (C안)
NO_KEY = "응답에 이 필드 키가 없음"  # 규칙 5
BAD_JSON = "응답이 JSON 객체가 아님"
BAD_CELL = "응답 칸의 모양이 다름"

# 규칙 4를 대신하는 값을 남기는 조건(설계 §값을 남기는 조건). 같은 응답에 셋을 모두 걸어 비교한다.
#   A: 근거 문장이 그 쪽에 있다.  B: A + 값이 근거 문장 안에 있다.
#   C: 근거 문장이 그 쪽에 있거나, 값이 그 쪽에 있다.
RULES = ("A", "B", "C")
DEFAULT_RULE = "C"  # 리포트 본 표와 extract()의 기본. reports/extract-tune.md에서 고른 안
# 이 조건으로 값을 비운 이유. 구조 규칙(1·2·3·5)이나 응답 모양 오류와 구분한다
RULE_BLANKS = (NOT_IN_PAGE, VALUE_NOT_IN_EVIDENCE, NEITHER_IN_PAGE)


class FieldExtractor:
    """필드 묶음 하나를 LLM에 묻고, 응답에서 근거가 있는 값만 남긴다."""

    def __init__(self, ask: Ask, field_set: FieldSet = EIGHT_FIELDS) -> None:
        """LLM과 물을 필드를 받아 둔다.

        Args:
            ask: 프롬프트를 주면 응답 JSON 문자열을 돌려주는 함수.
            field_set: 한 번에 물을 필드 묶음.
        """
        self.field_set = field_set
        self._ask = ask

    @property
    def last_usage(self) -> TokenUsage | None:
        """마지막 호출의 토큰 수. 토큰을 세지 않는 ask(테스트용 가짜)면 None."""
        return getattr(self._ask, "last_usage", None)

    def extract(
        self, pages: list[str], rule: str = DEFAULT_RULE, only_page: int | None = None
    ) -> ExtractionResult:
        """LLM을 한 번 불러 필드를 뽑고, rule안으로 근거를 못 찾는 칸을 비운다.

        Args:
            pages: 쪽 순서대로 놓은 공고문 텍스트.
            rule: 값을 남기는 조건. RULES 중 하나.
            only_page: 주면 그 쪽(1부터)만 LLM에 보여 준다.

        Returns:
            필드별 값과 비운 이유.

        Raises:
            ValueError: rule이 RULES에 없을 때.
        """
        if rule not in RULES:
            raise ValueError(f"값을 남기는 조건은 {RULES} 중 하나다: {rule!r}")
        return self.extract_by_rule(pages, only_page)[rule]

    def extract_by_rule(
        self, pages: list[str], only_page: int | None = None
    ) -> dict[str, ExtractionResult]:
        """LLM을 한 번 불러 같은 응답에 A·B·C안을 각각 건다.

        Args:
            pages: 쪽 순서대로 놓은 공고문 텍스트.
            only_page: 주면 그 쪽(1부터)만 LLM에 보여 준다.

        Returns:
            안 이름 -> 그 안으로 거른 결과.
        """
        # ask가 던진 예외를 응답 모양 오류로 삼키지 않게 try 밖에서 부른다
        reply = self._ask(self.field_set.build_prompt(pages, only_page))
        try:
            cells = json.loads(reply)
        except json.JSONDecodeError:
            cells = None
        return {rule: self._filter_reply(cells, pages, rule) for rule in RULES}

    def _filter_reply(self, cells: object, pages: list[str], rule: str) -> ExtractionResult:
        """응답에서 rule안을 통과한 값만 남기고, 비운 칸에는 이유를 적는다."""
        fields: dict[str, Extraction] = {}
        blank_reasons: dict[str, str] = {}
        for name in self.field_set.names:
            if reason := _find_blank_reason(cells, name, pages, rule):
                fields[name] = EMPTY_EXTRACTION
                blank_reasons[name] = reason
            else:
                cell = cells[name]
                fields[name] = Extraction(cell["value"].strip(), cell["evidence"], cell["page"])
        return ExtractionResult(fields, blank_reasons)


def _find_blank_reason(cells: object, name: str, pages: list[str], rule: str) -> str | None:
    """필드 하나의 값을 비워야 하는 이유. 남겨도 되면 None."""
    if not isinstance(cells, dict):
        return BAD_JSON
    if name not in cells:
        return NO_KEY
    cell = cells[name]
    if not isinstance(cell, dict) or not _has_text_values(cell):
        return BAD_CELL
    value, evidence, page = cell.get("value"), cell.get("evidence"), cell.get("page")
    if is_blank(value):
        return NO_VALUE
    if is_blank(evidence) or not isinstance(page, int) or isinstance(page, bool):
        return NO_EVIDENCE
    if not 1 <= page <= len(pages):
        return BAD_PAGE
    return _find_grounding_problem(value, evidence, pages[page - 1], rule)


def _has_text_values(cell: dict) -> bool:
    """값과 근거가 각각 문자열이거나 비어 있으면 True."""
    return all(cell.get(key) is None or isinstance(cell[key], str) for key in ("value", "evidence"))


def _find_grounding_problem(value: str, evidence: str, page_text: str, rule: str) -> str | None:
    """값을 남기는 조건(rule)에 걸리는 이유. 통과하면 None."""
    evidence_in_page = is_grounded(evidence, page_text)
    if rule == "C":
        value_in_page = contains_ignoring_whitespace(page_text, value)
        return None if evidence_in_page or value_in_page else NEITHER_IN_PAGE
    if not evidence_in_page:
        return NOT_IN_PAGE
    if rule == "B" and not contains_ignoring_whitespace(evidence, value):
        return VALUE_NOT_IN_EVIDENCE
    return None
