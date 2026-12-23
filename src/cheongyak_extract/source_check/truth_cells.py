"""청약홈 정답(HTML)과 공고문 PDF 값을 칸마다 맞춰 본다. 라벨 파일은 labels/pdf-values-20.json."""

from dataclasses import dataclass

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.errors import LabelFileError
from cheongyak_extract.evaluate.normalize import is_same_value
from cheongyak_extract.extract.grounding import is_grounded
from cheongyak_extract.quoted_value import QuotedValue, parse_quoted_value

CELL_COUNT = 160  # 공고 20건 × 필드 8개. 빈 파일이 「0/0」으로 깨끗해 보이지 않게 센다
CAUSES = ("표기 차이", "정정", "다른 값", "PDF에 없음")  # 같지 않은 칸의 원인. note 첫머리에 적는다
NO_CAUSE = "원인 미기재"


@dataclass(frozen=True)
class TruthCell:
    """HTML 값과 PDF 값을 맞춰 본 칸 하나.

    Attributes:
        pbno: 공고 번호.
        field: 필드 이름.
        html: 청약홈 상세 HTML의 값.
        pdf: 공고문 PDF에서 읽어 적은 값.
        page: PDF 값이 있는 쪽 번호.
        quote: PDF 값이 적힌 문장.
        note: 라벨에 적힌 메모.
        is_same: 정규화 뒤 두 값이 같다.
        is_ungrounded: quote가 있는데 그 쪽 텍스트에서 못 찾았다.
    """

    pbno: str
    field: str
    html: str | None
    pdf: str | None
    page: int | None
    quote: str | None
    note: str | None
    is_same: bool
    is_ungrounded: bool


@dataclass(frozen=True)
class RereadCell:
    """정답과 달라 틀렸다고 센 추출값을 PDF 값과 다시 맞춰 본 칸.

    Attributes:
        pbno: 공고 번호.
        field: 필드 이름.
        value: LLM이나 정규식이 채운 값.
        pdf: 공고문 PDF에서 읽어 적은 값.
        is_same: 정규화 뒤 두 값이 같다.
    """

    pbno: str
    field: str
    value: str | None
    pdf: str | None
    is_same: bool


@dataclass(frozen=True)
class TruthCheckResult:
    """대조 결과.

    Attributes:
        cells: 대조한 칸 전부.
        llm: LLM이 정답과 다른 값으로 채운 칸.
        regex: 정규식이 정답과 다른 값으로 채운 칸.
    """

    cells: list[TruthCell]
    llm: list[RereadCell]
    regex: list[RereadCell]


def match_pdf_labels(
    labels: object,
    truths: dict[str, dict[str, str | None]],
    pages_by_pbno: dict[str, list[str]],
    fields: tuple[str, ...] = FIELDS,
    cell_count: int = CELL_COUNT,
) -> list[TruthCell]:
    """공고마다 HTML 정답과 라벨의 PDF 값을 맞춰 본다.

    Args:
        labels: JSON에서 읽은 라벨 파일. 공고 번호 -> 필드 -> 칸.
        truths: 공고 번호 -> HTML 정답.
        pages_by_pbno: 공고 번호 -> 쪽별 텍스트.
        fields: 공고마다 있어야 할 필드.
        cell_count: 있어야 할 칸 수.

    Returns:
        공고 × 필드마다 한 칸.

    Raises:
        LabelFileError: 라벨에 공고나 필드가 빠졌거나 남을 때, 칸 수가 cell_count가 아닐 때.
    """
    if not isinstance(labels, dict):
        raise LabelFileError("라벨 파일의 맨 위는 공고번호를 키로 하는 객체여야 한다")
    cells = []
    for pbno, truth in truths.items():
        for name, label in _read_notice_labels(pbno, labels.get(pbno), fields).items():
            cells.append(_match_cell(pbno, name, truth[name], label, pages_by_pbno[pbno]))
    if extra := set(labels) - set(truths):
        raise LabelFileError(f"라벨에 대조 대상이 아닌 공고가 있다: {sorted(extra)}")
    if len(cells) != cell_count:
        raise LabelFileError(f"칸이 {len(cells)}개다. {cell_count}개여야 한다")
    return cells


def _read_notice_labels(
    pbno: str, notice: object, fields: tuple[str, ...]
) -> dict[str, QuotedValue]:
    """공고 하나의 라벨을 검사하고 필드 순서대로 읽는다."""
    if notice is None:
        raise LabelFileError(f"{pbno}: 라벨에 이 공고가 없다")
    if not isinstance(notice, dict):
        raise LabelFileError(f"{pbno}: 공고의 라벨은 필드를 키로 하는 객체여야 한다")
    if extra := set(notice) - set(fields):
        raise LabelFileError(f"{pbno}: 라벨에 필드가 더 있다: {sorted(extra)}")
    labels = {}
    for name in fields:
        if name not in notice:
            raise LabelFileError(f"{pbno}: 라벨에 필드 {name}이(가) 없다")
        labels[name] = parse_quoted_value(f"{pbno} {name}", notice[name])
    return labels


def _match_cell(
    pbno: str, name: str, html: str | None, label: QuotedValue, pages: list[str]
) -> TruthCell:
    return TruthCell(
        pbno=pbno,
        field=name,
        html=html,
        pdf=label.value,
        page=label.page,
        quote=label.quote,
        note=label.note,
        is_same=is_same_value(name, html, label.value),
        is_ungrounded=not is_quote_found(label.quote, label.page, pages),
    )


def is_quote_found(quote: str | None, page: int | None, pages: list[str]) -> bool:
    """근거 문장이 적힌 쪽에 있으면 True. 근거를 안 적은 칸은 찾을 것이 없으므로 True.

    Args:
        quote: 근거 문장. 안 적었으면 None.
        page: 근거가 있다고 적힌 쪽 번호.
        pages: 쪽별 텍스트.

    Returns:
        찾았거나 찾을 근거가 없으면 True.
    """
    if quote is None:
        return True
    return page is not None and 1 <= page <= len(pages) and is_grounded(quote, pages[page - 1])


def reread_with_pdf(
    cells: list[TruthCell], values: dict[tuple[str, str], str | None]
) -> list[RereadCell]:
    """추출값이 PDF 값과 정규화 뒤 같은지 칸마다 본다.

    Args:
        cells: 대조한 칸.
        values: (공고, 필드) -> LLM이나 정규식이 채운 값.

    Returns:
        values의 칸마다 한 줄.

    Raises:
        ValueError: values에 대조하지 않은 칸이 있을 때.
    """
    pdf_values = {(cell.pbno, cell.field): cell.pdf for cell in cells}
    reread_cells = []
    for (pbno, name), value in values.items():
        if (pbno, name) not in pdf_values:
            raise ValueError(f"{pbno} {name}: 대조한 160칸에 없는 칸이다")
        pdf = pdf_values[pbno, name]
        reread_cells.append(RereadCell(pbno, name, value, pdf, is_same_value(name, value, pdf)))
    return reread_cells


def find_cause(note: str | None) -> str:
    """note 첫머리(`:` 앞)에 적힌 원인. CAUSES에 없으면 NO_CAUSE.

    Args:
        note: 라벨에 적힌 메모.

    Returns:
        원인 이름.
    """
    head = (note or "").split(":", 1)[0].strip()
    return head if head in CAUSES else NO_CAUSE
