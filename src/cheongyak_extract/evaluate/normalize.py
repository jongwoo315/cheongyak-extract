"""비교 직전에 정답과 추출값을 같은 꼴로 맞춘다.

종류 목록은 설계 문서 §설계 결정, 세부 규칙은 아래 함수와 tests/test_normalize.py.
"""

import re
from collections.abc import Callable

from cheongyak_extract.constants import FIELD_KINDS
from cheongyak_extract.utils.text import collapse_whitespace, remove_whitespace

_DATE = re.compile(r"(?<!\d)(\d{4})\s*[-.]\s*(\d{1,2})\s*[-.]\s*(\d{1,2})(?!\d)")
# 끝 연도를 생략한 범위(2026.11.10~11.11)는 날짜 하나로 읽지 않는다
_OPEN_DATE_RANGE = re.compile(r"~\s*\d{1,2}\s*[.-]\s*\d{1,2}")
# 끝 연도를 생략한 월 범위(2029년 8월~9월)는 월 하나로 읽지 않는다
_OPEN_MONTH_RANGE = re.compile(r"~\s*\d{1,2}(?!\d)")
# 일까지 적힌 날짜(2029.08.15)는 월로 읽지 않는다
_MONTH = re.compile(r"(?<!\d)(\d{4})\s*(?:[-.]|년)\s*(\d{1,2})(?!\d)(?!\s*[-.]\s*\d)")
_DAY_AFTER_MONTH = re.compile(r"월\s*\d{1,2}\s*일")
_LEGAL_FORM = re.compile(r"\(주\)|㈜|주식회사")
_COUNT = re.compile(r"(?<![\d,])(\d{1,3}(?:,\d{3})+|\d+)\s*세대")


def is_same_value(field: str, left: str | None, right: str | None) -> bool:
    """두 값이 정규화 뒤 같으면 True. 둘 다 비어 있어도 같다고 본다.

    Args:
        field: 필드 이름. 정규화 방법을 고른다.
        left: 맞춰 볼 값.
        right: 맞춰 볼 다른 값.

    Returns:
        정규화 뒤 같으면 True.
    """
    return normalize(field, left) == normalize(field, right)


def normalize(field: str, value: str | None) -> str | None:
    """비교용 정규형을 만든다.

    Args:
        field: 필드 이름. 정규화 종류는 constants.FIELD_KINDS가 정한다.
        value: 정답이나 추출값.

    Returns:
        정규형. 빈 값은 None, 못 읽거나 종류가 없으면 양끝 공백만 지운 원본.
    """
    text = (value or "").strip()
    if not text:
        return None
    normalizer = NORMALIZERS.get(FIELD_KINDS.get(field, ""))
    return (normalizer(text) if normalizer else None) or text


def _normalize_date(text: str) -> str | None:
    dates = _DATE.findall(text)
    # 신문명·URL은 떼도 되지만 둘째 날짜는 값이다
    if len(dates) != 1 or _OPEN_DATE_RANGE.search(text):
        return None
    return _format_date(*dates[0])


def _normalize_period(text: str) -> str | None:
    dates = _DATE.findall(text)
    if len(dates) != 2:  # 시작만 있거나 셋 이상이면 기간으로 읽지 않는다
        return None
    return "~".join(_format_date(*date) for date in dates)


def _format_date(year: str, month: str, day: str) -> str:
    return f"{year}-{int(month):02d}-{int(day):02d}"


def _normalize_month(text: str) -> str | None:
    months = _MONTH.findall(text)
    # 범위·일까지 적힌 날짜
    if len(months) != 1 or _DAY_AFTER_MONTH.search(text) or _OPEN_MONTH_RANGE.search(text):
        return None
    year, month = months[0]
    return f"{year}-{int(month):02d}"


def _normalize_companies(text: str) -> str | None:
    # 회사가 여럿이면 쉼표나 줄바꿈으로 나뉜다. 순서만 다른 것은 같게 본다
    names = (remove_whitespace(_LEGAL_FORM.sub("", name)) for name in re.split(r"[,\n]", text))
    return ",".join(sorted(name for name in names if name)) or None


def _normalize_count(text: str) -> str | None:
    counts = {count.replace(",", "") for count in _COUNT.findall(text)}
    return counts.pop() if len(counts) == 1 else None  # 세대수가 여럿 적힌 문장은 고르지 않는다


def _normalize_address(text: str) -> str:
    # 지우지 않고 공백으로 바꾼다. 지우면 `일원(평택`은 `일원평택`,
    # `일원 (평택`은 `일원 평택`이 되어 서로 달라진다
    return collapse_whitespace(re.sub(r"[(),]", " ", text))


NORMALIZERS: dict[str, Callable[[str], str | None]] = {
    "날짜": _normalize_date,
    "기간": _normalize_period,
    "월": _normalize_month,
    "회사명": _normalize_companies,
    "세대수": _normalize_count,
    "주소": _normalize_address,
}
