"""리포트에 쓰는 markdown 표와 숫자 표기."""

from collections.abc import Iterable, Sequence


def render_table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    """markdown 표를 만든다. 칸은 format_cell로 바꿔 쓴다.

    Args:
        headers: 머리글.
        rows: 줄마다 머리글과 같은 수의 칸.

    Returns:
        줄바꿈으로 끝나는 표.
    """
    lines = ["| " + " | ".join(headers) + " |", "|" + " --- |" * len(headers)]
    lines += ["| " + " | ".join(format_cell(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def format_cell(value: object) -> str:
    """표가 깨지지 않게 줄바꿈과 `|`를 바꾼다. None은 `—`로 쓴다.

    Args:
        value: 칸에 쓸 값.

    Returns:
        표 칸에 넣을 글자.
    """
    text = "—" if value is None else str(value)
    return text.replace("\n", " ⏎ ").replace("|", "\\|")


def format_count_share(count: int, total: int, decimals: int = 1) -> str:
    """`75 (85.2%)`처럼 개수와 비율을 쓴다.

    Args:
        count: 개수.
        total: 비율의 분모. 0이면 비율은 `—`로 쓴다.
        decimals: 비율의 소수점 아래 자릿수.
    """
    return f"{count} ({count / total:.{decimals}%})" if total else f"{count} (—)"


def format_ratio(count: int, total: int) -> str:
    """`136/160 (85.0%)`처럼 분자/분모와 비율을 쓴다. total이 0이면 비율은 `—`다.

    Args:
        count: 분자.
        total: 분모.

    Returns:
        분자/분모와 비율.
    """
    return f"{count}/{total} ({count / total:.1%})" if total else f"{count}/{total} (—)"
