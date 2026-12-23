"""공고별 추출 결과를 정답과 맞춰 센다. 지표 정의는 146-1025-design-skeleton.md §리포트 지표."""

from dataclasses import dataclass, field, replace
from itertools import product

from cheongyak_extract.evaluate.normalize import is_same_value
from cheongyak_extract.extract.field_extractor import BAD_PAGE, NO_EVIDENCE, RULE_BLANKS
from cheongyak_extract.extract.grounding import is_grounded
from cheongyak_extract.models import EMPTY_EXTRACTION, Extraction, ExtractionResult, TokenUsage
from cheongyak_extract.utils.text import is_blank

# 정답이 있는 칸의 상태
RIGHT, BLANK, WRONG = "right", "blank", "wrong"
# 근거 규칙(2·3)과 값을 남기는 조건(4)으로 비운 칸은 LLM이 값을 줬다가 코드가 비운 칸이다
_GAVE_THEN_BLANKED = (NO_EVIDENCE, BAD_PAGE, *RULE_BLANKS)


@dataclass(frozen=True)
class Doc:
    """공고 하나의 정답과 추출 결과.

    Attributes:
        pbno: 공고 번호.
        truth: 필드 -> 청약홈 정답. 정답이 없으면 None.
        extracted: 필드 -> 뽑은 값.
        pages: 추출에 쓴 쪽별 텍스트.
        blank_reasons: 비운 필드 -> 비운 이유.
        usage: LLM 토큰 수. 정규식이거나 세지 않는 LLM이면 None.
        results_by_rule: 같은 LLM 응답에 건 A·B·C안 결과. 정규식이면 비어 있다.
    """

    pbno: str
    truth: dict[str, str | None]
    extracted: dict[str, Extraction]
    pages: list[str]
    blank_reasons: dict[str, str] = field(default_factory=dict)
    usage: TokenUsage | None = None
    results_by_rule: dict[str, ExtractionResult] = field(default_factory=dict)

    def with_rule(self, rule: str) -> "Doc":
        """뽑은 값과 비운 이유를 rule안 결과로 바꾼 Doc을 만든다.

        Args:
            rule: 값을 남기는 조건(A·B·C).

        Returns:
            값과 비운 이유만 바뀐 새 Doc.

        Raises:
            KeyError: 이 공고에 그 안의 결과가 없을 때.
        """
        result = self.results_by_rule[rule]
        return replace(self, extracted=result.fields, blank_reasons=result.blank_reasons)

    def find_extraction(self, name: str) -> Extraction:
        """그 필드에서 뽑은 값. 없으면 EMPTY_EXTRACTION.

        Args:
            name: 필드 이름.

        Returns:
            뽑은 값.
        """
        return self.extracted.get(name, EMPTY_EXTRACTION)

    def judge_cell(self, name: str) -> str | None:
        """정답과 맞춰 본 칸의 상태(RIGHT·BLANK·WRONG). 정답이 없으면 None.

        Args:
            name: 필드 이름.

        Returns:
            칸 상태.
        """
        truth, value = self.truth.get(name), self.find_extraction(name).value
        if is_blank(truth):
            return None
        if is_blank(value):
            return BLANK
        return RIGHT if is_same_value(name, value, truth) else WRONG

    def is_evidence_on_its_page(self, name: str) -> bool:
        """근거 문장이 적힌 쪽에 실제로 있으면 True. 쪽을 안 적었으면 False.

        Args:
            name: 필드 이름.

        Returns:
            근거가 그 쪽에 있으면 True.
        """
        extraction = self.find_extraction(name)
        if extraction.page is None or not 1 <= extraction.page <= len(self.pages):
            return False
        return is_grounded(extraction.evidence, self.pages[extraction.page - 1])


@dataclass(frozen=True)
class FieldMetrics:
    """필드 하나를 여러 공고에서 센 결과. 비율은 분모가 0이면 None이다.

    Attributes:
        field: 필드 이름.
        with_truth: 정답이 있는 칸 수.
        accuracy: 정답이 있는 칸 중 맞은 비율.
        blank_rate: 정답이 있는 칸 중 비운 비율.
        fabricated: 값을 채웠는데 근거 문장이 공고문 어디에도 없는 칸 수.
        filled_empty: 정답이 없는데 값을 채운 칸 수.
        evidence_page_rate: 쪽을 적은 칸 중 근거 문장이 그 쪽에 있는 비율.
        wrong: 틀리게 채운 칸 수.
        ungrounded: 근거를 확인 못해 코드가 비운 칸 수.
    """

    field: str
    with_truth: int
    accuracy: float | None
    blank_rate: float | None
    fabricated: int
    filled_empty: int
    evidence_page_rate: float | None
    wrong: int = 0
    ungrounded: int = 0


@dataclass(frozen=True)
class CellCounts:
    """정답이 있는 칸을 상태별로 센 수.

    Attributes:
        total: 정답이 있는 칸.
        right: 맞은 칸.
        blank: 비운 칸.
        wrong: 틀리게 채운 칸.
        given: LLM이 값을 준 칸. 코드가 근거를 확인 못해 비운 칸도 들어 있다.
        rule_blanked: 그중 값을 남기는 조건(A·B·C안)으로 비운 칸.
    """

    total: int
    right: int
    blank: int
    wrong: int
    given: int
    rule_blanked: int


def measure_field(docs: list[Doc], name: str) -> FieldMetrics:
    """필드 하나의 지표를 센다.

    Args:
        docs: 채점할 공고.
        name: 필드 이름.

    Returns:
        필드 하나의 지표.
    """
    states = [doc.judge_cell(name) for doc in docs]
    with_truth = len(states) - states.count(None)
    filled_docs = [doc for doc in docs if not is_blank(doc.find_extraction(name).value)]
    paged_docs = [doc for doc in docs if doc.find_extraction(name).page is not None]
    return FieldMetrics(
        field=name,
        with_truth=with_truth,
        accuracy=_divide(states.count(RIGHT), with_truth),
        blank_rate=_divide(states.count(BLANK), with_truth),
        fabricated=sum(
            not is_grounded(doc.find_extraction(name).evidence, "\n".join(doc.pages))
            for doc in filled_docs
        ),
        filled_empty=sum(doc.judge_cell(name) is None for doc in filled_docs),
        evidence_page_rate=_divide(
            sum(doc.is_evidence_on_its_page(name) for doc in paged_docs), len(paged_docs)
        ),
        wrong=states.count(WRONG),
        ungrounded=sum(
            state is not None and doc.blank_reasons.get(name) in RULE_BLANKS
            for doc, state in zip(docs, states, strict=True)
        ),
    )


def count_cells(docs: list[Doc], fields: tuple[str, ...]) -> CellCounts:
    """정답이 있는 칸을 상태별로 센다.

    Args:
        docs: 채점할 공고.
        fields: 셀 필드.

    Returns:
        상태별 칸 수.
    """
    states: list[str] = []
    reasons: list[str | None] = []
    for doc, name in product(docs, fields):
        state = doc.judge_cell(name)
        if state is not None:
            states.append(state)
            reasons.append(doc.blank_reasons.get(name))
    return CellCounts(
        total=len(states),
        right=states.count(RIGHT),
        blank=states.count(BLANK),
        wrong=states.count(WRONG),
        given=sum(
            state != BLANK or reason in _GAVE_THEN_BLANKED
            for state, reason in zip(states, reasons, strict=True)
        ),
        rule_blanked=sum(reason in RULE_BLANKS for reason in reasons),
    )


def _divide(count: int, total: int) -> float | None:
    return count / total if total else None
