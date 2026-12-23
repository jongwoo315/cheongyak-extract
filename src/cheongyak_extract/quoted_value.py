"""정답 파일의 칸 하나: PDF에서 읽은 값과 그 근거. 정답 파일 둘이 같은 꼴을 쓴다."""

from dataclasses import dataclass

from cheongyak_extract.errors import LabelFileError

_KEYS = {"value", "quote", "page", "note"}


@dataclass(frozen=True)
class QuotedValue:
    """사람이나 구현 루프가 PDF를 보고 적은 값.

    Attributes:
        value: 값. PDF에 없으면 None.
        quote: 값이 적힌 공고문 문장.
        page: 그 문장이 있는 쪽 번호. 1부터 센다.
        note: 메모.
    """

    value: str | None
    quote: str | None
    page: int | None
    note: str | None


def parse_quoted_value(where: str, raw: object) -> QuotedValue:
    """정답 파일의 칸을 검사하고 읽는다.

    Args:
        where: 오류 문구에 쓸 칸 이름(공고 번호와 필드).
        raw: JSON에서 읽은 칸.

    Returns:
        검사를 통과한 칸.

    Raises:
        LabelFileError: 키가 다르거나, 형식이 틀렸거나, 값·근거·쪽 중 일부만 있을 때.
    """
    if not isinstance(raw, dict) or set(raw) != _KEYS:
        raise LabelFileError(f"{where}: 칸은 {sorted(_KEYS)} 키를 모두 가진 객체여야 한다")
    if not all(raw[key] is None or isinstance(raw[key], str) for key in ("value", "quote", "note")):
        raise LabelFileError(f"{where}: value·quote·note는 문자열이거나 null이어야 한다")
    if not is_page_number_or_none(raw["page"]):
        raise LabelFileError(f"{where}: page는 1 이상의 정수이거나 null이어야 한다")
    if any(raw[key] is not None and not raw[key].strip() for key in ("value", "quote")):
        raise LabelFileError(f"{where}: 값이 없으면 빈 문자열이 아니라 null로 적는다")
    if len({raw[key] is None for key in ("value", "quote", "page")}) != 1:
        raise LabelFileError(f"{where}: value·quote·page는 모두 있거나 모두 null이어야 한다")
    return QuotedValue(**raw)


def is_page_number_or_none(page: object) -> bool:
    """1 이상의 정수이거나 None이면 True. JSON의 true·false는 정수로 보지 않는다.

    Args:
        page: JSON에서 읽은 쪽 번호.

    Returns:
        쓸 수 있는 쪽 번호이거나 비어 있으면 True.
    """
    return page is None or (isinstance(page, int) and not isinstance(page, bool) and page >= 1)
