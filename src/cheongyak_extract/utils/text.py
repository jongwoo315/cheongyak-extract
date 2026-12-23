"""공백을 다루는 작은 함수."""

import re


def is_blank(text: str | None) -> bool:
    """값이 없거나 공백뿐이면 True를 돌려준다."""
    return not (text or "").strip()


def remove_whitespace(text: str) -> str:
    """공백과 줄바꿈을 모두 지운다. 줄이 끊긴 PDF 문장을 비교할 때 쓴다."""
    return re.sub(r"\s+", "", text)


def collapse_whitespace(text: str) -> str:
    """이어진 공백과 줄바꿈을 한 칸으로 줄이고 양끝 공백을 지운다."""
    return " ".join(text.split())
