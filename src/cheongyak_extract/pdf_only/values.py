"""PDF에만 적힌 필드 3개의 정규형과 값의 꼴 검사.

정규형은 docs/plans/152-1031-design-pdf-only-fields.md §필드 3개의 뜻.
"""

import re

from cheongyak_extract.constants import PDF_FIELDS, RESALE, RESIDENT
from cheongyak_extract.utils.text import is_blank, remove_whitespace

_YEARS = re.compile(r"(\d+)\s*년")
_MONTHS = re.compile(r"(\d+)\s*개월")
_PERIOD = re.compile(r"(\d+)\s*(년|개월)")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_ONE_REGION = re.compile(r"[^/%]*\S[^/%]*\d+(?:\.\d+)?\s*%")  # 「지역 이름 N%」 한 토막
_LOCAL_ONLY = "해당지역100%"  # 비율 없이 해당지역 거주자 우선만 적힌 공고의 약속(공백을 지운 꼴)


def normalize_pdf_value(field: str, value: str | None) -> str | None:
    """비교용 정규형을 만든다. 꼴은 설계 §필드 3개의 뜻 표.

    Args:
        field: PDF_FIELDS 중 하나.
        value: 정답이나 LLM이 준 값.

    Returns:
        정규형. 값이 없거나 못 읽으면 None.

    Raises:
        ValueError: field가 PDF_FIELDS에 없을 때.
    """
    if field not in PDF_FIELDS:
        raise ValueError(f"세 필드가 아니다: {field!r}")
    if is_blank(value):
        return None
    if field == RESALE:
        return _normalize_periods(value)
    percents = _PERCENT.findall(value)
    if field == RESIDENT:  # 0%인 지역은 쓰지 않는 꼴이라 정규형에서 뺀다
        percents = [percent for percent in percents if float(percent) != 0]
    return "/".join(_strip_trailing_zeros(percent) for percent in percents) or None


def _normalize_periods(value: str) -> str | None:
    """쉼표로 이은 기간들을 개월 수로 바꿔 짧은 것부터 잇는다. 하나라도 못 읽으면 None."""
    months = [_count_months(period) for period in value.split(",")]
    if any(month is None for month in months):
        return None
    return ",".join(str(month) for month in sorted(set(months)))


def _count_months(period: str) -> int | None:
    if remove_whitespace(period) == "없음":
        return 0
    years, months = _YEARS.findall(period), _MONTHS.findall(period)
    if not years and not months:
        return None
    return 12 * sum(map(int, years)) + sum(map(int, months))


def _strip_trailing_zeros(number: str) -> str:
    return number.rstrip("0").rstrip(".") if "." in number else number


def is_percent_sum_off(value: str | None) -> bool:
    """값에 적힌 %를 모두 더해 100이 아니면 True. %가 없으면 합을 말할 수 없으므로 False.

    Args:
        value: 정답이나 LLM이 준 값.

    Returns:
        합이 100이 아니면 True.
    """
    percents = _PERCENT.findall(value or "")
    return bool(percents) and abs(sum(map(float, percents)) - 100) > 1e-9


def has_resident_form(value: str) -> bool:
    """거주지 값이 설계 §값의 꼴과 계산 표의 꼴이면 True.

    `해당지역 100%` 하나이거나, `이름 N% / 이름 N% ...`로 둘 이상이다. 0%인 지역은 쓰지 않는다.
    `해당지역 100%`를 다른 토막과 섞지 않는다. 한 지역 100%는 `해당지역 100%`로 쓴다.

    Args:
        value: 거주지 정답 값.

    Returns:
        꼴이 맞으면 True.
    """
    if remove_whitespace(value) == _LOCAL_ONLY:
        return True
    regions = value.split("/")
    if len(regions) < 2 or not all(_ONE_REGION.fullmatch(region.strip()) for region in regions):
        return False
    if any(remove_whitespace(region) == _LOCAL_ONLY for region in regions):
        return False
    return all(float(percent) != 0 for percent in _PERCENT.findall(value))


def find_unquoted_numbers(field: str, value: str, quote: str) -> list[str]:
    """값에 쓴 숫자 중 근거 문장에 없는 것을 찾는다.

    정규형으로 바꾸기 전, 값에 적은 글자 그대로 본다. 전매제한은 숫자와 단위(년·개월)를 짝으로 본다.
    예외가 둘 있다. `해당지역 100%`는 비율이 안 적힌 경우의 약속이라 근거에 100이 없어도 된다.
    `없음`은 숫자가 없으므로 근거에서 「전매」 뒤 숫자 없이 가까이 「없」이 있는지 본다.

    Args:
        field: 필드 이름.
        value: 정답에 적은 값.
        quote: 정답에 적은 근거 문장.

    Returns:
        근거에 없는 숫자(전매제한은 `3년`처럼 단위까지). 다 있으면 빈 목록.
    """
    flat_value, flat_quote = remove_whitespace(value), remove_whitespace(quote)
    if field == RESIDENT and flat_value == _LOCAL_ONLY:
        return []
    if flat_value == "없음":
        return [] if re.search(r"전매\D{0,10}없", flat_quote) else ["없"]
    if field == RESALE:  # 숫자만 같고 단위가 다른 오타(3년 대 3개월)를 걸러낸다
        periods = dict.fromkeys(f"{number}{unit}" for number, unit in _PERIOD.findall(value))
        return [
            period
            for period in periods
            if not re.search(rf"(?<![\d.]){re.escape(period)}", flat_quote)
        ]
    numbers = dict.fromkeys(_NUMBER.findall(value))
    return [number for number in numbers if not _contains_number(flat_quote, number)]


def _contains_number(text: str, number: str) -> bool:
    """number가 다른 숫자의 일부가 아닌 채로 있으면 True(130은 1130 안에 있지 않다)."""
    return re.search(rf"(?<![\d.]){re.escape(number)}(?!\d|\.\d)", text) is not None
