"""PDF에만 적힌 필드의 LLM 값을 수동 정답과 맞춰 본 결과."""

from dataclasses import dataclass

from cheongyak_extract.models import SkippedNotice
from cheongyak_extract.pdf_only.labels import LabelCell
from cheongyak_extract.pdf_only.values import normalize_pdf_value
from cheongyak_extract.utils.text import is_blank

# 칸 상태 다섯. 정답에 값이 있는 칸은 앞 셋, 정답이 null인 칸은 뒤 둘
RIGHT, BLANK, OTHER = "맞음", "비움", "다른 값으로 채움"
NULL_BLANK, NULL_FILLED = "null에 비움", "null에 값을 채움"


@dataclass(frozen=True)
class ScoredCell:
    """정답과 맞춰 본 칸 하나.

    Attributes:
        pbno: 공고 번호.
        field: 필드 이름.
        truth: 정답. 공고문에 없으면 None.
        value: LLM이 준 값 중 근거가 확인돼 남긴 값.
        evidence: LLM이 준 근거 문장.
        page: LLM이 준 근거 쪽.
        state: 칸 상태.
        blank_reason: 비운 이유. LLM이 스스로 비운 칸도 들어 있다.
        truth_page: 정답 근거 쪽.
        source: 거주지를 읽은 곳(묶음 규칙이나 전체 텍스트). 거주지가 아니면 None.
        is_sum_off: 거주지 LLM 값의 %를 더하면 100이 아니다.
    """

    pbno: str
    field: str
    truth: str | None
    value: str | None
    evidence: str | None
    page: int | None
    state: str
    blank_reason: str | None
    truth_page: int | None = None
    source: str | None = None
    is_sum_off: bool = False


@dataclass(frozen=True)
class PdfEvalResult:
    """정답 파일 하나를 잰 결과.

    Attributes:
        cells: 잰 칸.
        skipped: 건너뛴 공고와 이유. 잰 칸에서 빠졌다.
        flagged_labels: 정답 검사에 걸린 칸.
        input_tokens: 입력 토큰 합계.
    """

    cells: list[ScoredCell]
    skipped: list[SkippedNotice]
    flagged_labels: list[LabelCell]
    input_tokens: int


def judge_pdf_cell(field: str, truth: str | None, value: str | None) -> str:
    """정답과 LLM 값을 정규형으로 맞춰 본 칸 상태.

    Args:
        field: 필드 이름.
        truth: 정답. 공고문에 없으면 None.
        value: LLM이 준 값.

    Returns:
        칸 상태 다섯 중 하나.
    """
    if truth is None:
        return NULL_BLANK if is_blank(value) else NULL_FILLED
    if is_blank(value):
        return BLANK
    normalized_truth = normalize_pdf_value(field, truth)
    if normalized_truth is None:
        return OTHER
    return RIGHT if normalize_pdf_value(field, value) == normalized_truth else OTHER
