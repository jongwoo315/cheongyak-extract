"""정규식 baseline. 라벨 뒤의 값을 줍는 단순한 패턴만 쓴다.

FieldExtractor와 같은 꼴(Extraction)을 돌려준다. 공고별 예외는 두지 않는다
(설계 문서 §정규식 추출기의 모양). 시행사·시공사만 예외로 상호 줄을 칸으로 나눠
첫 칸을 시행사, 나머지를 시공사로 읽는다. 시공사가 약한 이유가 이것이다.
근거는 패턴이 걸린 줄, 쪽은 그 줄이 있는 쪽이다. 필드마다 파인더를 순서대로 써서
값이 나오는 첫 줄을 쓴다(라벨만 있고 값이 없는 줄은 건너뛴다).
"""

import re
from collections.abc import Callable

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.models import EMPTY_EXTRACTION, Extraction

_DATE = r"\d{4}\s*[.-]\s*\d{1,2}\s*[.-]\s*\d{1,2}\.?"
_COUNT = r"(?<![\d,])(\d{1,3}(?:,\d{3})+|\d+)\s*세대"

_LOCATION = re.compile(r"공급위치\s*:\s*(?P<value>\S.*)")
_SCALE = re.compile(r"공급규모(?:\s*및\s*내역)?\s*:\s*(?P<value>\S.*)")
_NOTICE_DATE = re.compile(rf"모집\s*공고일\s*(?:은|인|는|:)?\s*(?P<value>{_DATE})")
_WINNER_DATE = re.compile(rf"당첨자\s*발표일?\s*(?:은|인|는|:)?\s*(?P<value>{_DATE})")
_CONTRACT = re.compile(
    rf"(?:정당\s*계약|계약\s*(?:체결\s*)?(?:기간|일)|계약\s*체결)\s*[:(]?\s*(?P<start>{_DATE})"
    r"(?:\s*\([^)]*\))?\s*[~∼-]\s*(?:(?P<year>\d{4})\s*[.-]\s*)?"
    r"(?P<month>\d{1,2})\s*[.-]\s*(?P<day>\d{1,2})\.?"
)
_MOVE_IN = re.compile(
    r"입주\s*(?:시기|예정(?:시기|일|월)?)\s*:?\s*"
    r"(?P<value>\d{4}\s*(?:년\s*\d{1,2}\s*월|\.\s*\d{1,2}))"
)
_OWNER_HEADER = re.compile(r"구\s*분.*(?:사업주체|시행)")
_COMPANY_ROW = re.compile(r"^\s*상\s*호(?:\s*명)?\s{2,}(?P<value>\S.*)$")
_OWNER_LABEL = re.compile(r"^\s*사업주체\s{2,}(?P<value>\S.*)$")
_HEADER_LOOKBACK = 3

Finder = Callable[[list[str], int], str | None]  # (쪽의 줄들, 볼 줄 번호) -> 값


def regex_extract(pages: list[str]) -> dict[str, Extraction]:
    """공고문 텍스트에서 필드 8개를 정규식으로 뽑는다.

    Args:
        pages: 쪽 순서대로 놓은 공고문 텍스트.

    Returns:
        필드 이름 -> 뽑은 값. 못 찾은 필드는 EMPTY_EXTRACTION.
    """
    return {field: _extract_field(pages, _FINDERS[field]) for field in FIELDS}


def _extract_field(pages: list[str], finders: tuple[Finder, ...]) -> Extraction:
    """파인더를 순서대로 써서 처음 찾은 값을 돌려준다."""
    for finder in finders:
        extraction = _find_first_value(pages, finder)
        if extraction != EMPTY_EXTRACTION:
            return extraction
    return EMPTY_EXTRACTION


def _find_first_value(pages: list[str], finder: Finder) -> Extraction:
    """파인더가 값을 돌려주는 첫 줄을 근거로 쓴다."""
    for page_number, text in enumerate(pages, start=1):
        lines = text.splitlines()
        for index, line in enumerate(lines):
            value = finder(lines, index)
            if value and value.strip():
                return Extraction(value.strip(), line.strip(), page_number)
    return EMPTY_EXTRACTION


def _build_label_finder(pattern: re.Pattern[str]) -> Finder:
    """라벨 뒤의 값을 pattern의 `value` 그룹으로 그대로 읽는 파인더를 만든다."""

    def find_labelled_value(lines: list[str], index: int) -> str | None:
        matched = pattern.search(lines[index])
        return matched.group("value") if matched else None

    return find_labelled_value


def _find_scale(lines: list[str], index: int) -> str | None:
    """공급규모 줄의 세대수. 「일반분양 N세대」가 있으면 그것, 없으면 마지막 세대수."""
    matched = _SCALE.search(lines[index])
    if not matched:
        return None
    scale_text = matched.group("value")
    if general_sale := re.search(rf"일반분양\s*{_COUNT}", scale_text):
        return f"{general_sale.group(1)}세대"
    counts = re.findall(_COUNT, scale_text)
    return f"{counts[-1]}세대" if counts else None


def _find_contract_period(lines: list[str], index: int) -> str | None:
    """계약 기간. 끝 날짜에 연도가 없으면 시작 연도를 붙인다."""
    matched = _CONTRACT.search(lines[index])
    if not matched:
        return None
    start = matched.group("start").rstrip(".")
    end_year = matched.group("year") or re.match(r"\d{4}", start).group()
    return f"{start}. ~ {end_year}.{matched.group('month')}.{matched.group('day')}."


def _find_owner(lines: list[str], index: int) -> str | None:
    """상호 줄의 첫 칸을 시행사로 읽는다."""
    cells = _split_company_row(lines, index)
    return cells[0] if cells else None


def _find_builders(lines: list[str], index: int) -> str | None:
    """상호 줄의 둘째 칸부터를 시공사로 읽는다."""
    return ", ".join(_split_company_row(lines, index)[1:]) or None


def _split_company_row(lines: list[str], index: int) -> list[str]:
    """사업주체·시행 머리글 바로 아래 상호 줄의 칸들. 감리 표처럼 머리글이 다르면 빈 목록."""
    matched = _COMPANY_ROW.match(lines[index])
    if not matched:
        return []
    lines_above = [line for line in lines[max(0, index - _HEADER_LOOKBACK) : index] if line.strip()]
    if not any(_OWNER_HEADER.search(line) for line in lines_above):
        return []
    # ㈜가 `주(   )`로 풀려 나오는 PDF 텍스트
    row = re.sub(r"주\(\s*\)", "(주)", matched.group("value"))
    return re.split(r"\s{2,}", row.strip())


def _find_owner_by_label(lines: list[str], index: int) -> str | None:
    """「사업주체」 라벨 줄의 첫 칸."""
    matched = _OWNER_LABEL.match(lines[index])
    return re.split(r"\s{2,}", matched.group("value").strip())[0] if matched else None


# 앞 파인더가 못 찾을 때만 다음 파인더를 쓴다
_FINDERS: dict[str, tuple[Finder, ...]] = {
    "공급위치": (_build_label_finder(_LOCATION),),
    "공급규모": (_find_scale,),
    "모집공고일": (_build_label_finder(_NOTICE_DATE),),
    "당첨자 발표일": (_build_label_finder(_WINNER_DATE),),
    "계약일": (_find_contract_period,),
    "시행사": (_find_owner, _find_owner_by_label),
    "시공사": (_find_builders,),
    "입주예정월": (_build_label_finder(_MOVE_IN),),
}
