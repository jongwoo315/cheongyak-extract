"""공백을 다루는 작은 함수."""

import re


def is_blank(text: str | None) -> bool:
    """값이 없거나 공백뿐이면 True를 돌려준다.

    Args:
        text: 볼 값.

    Returns:
        비어 있으면 True.
    """
    return not (text or "").strip()


def remove_whitespace(text: str) -> str:
    """공백과 줄바꿈을 모두 지운다. 줄이 끊긴 PDF 문장을 비교할 때 쓴다.

    Args:
        text: 원래 글.

    Returns:
        공백이 없는 글.
    """
    return re.sub(r"\s+", "", text)


def collapse_whitespace(text: str) -> str:
    """이어진 공백과 줄바꿈을 한 칸으로 줄이고 양끝 공백을 지운다.

    Args:
        text: 원래 글.

    Returns:
        공백을 줄인 글.
    """
    return " ".join(text.split())
