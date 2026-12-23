"""상세 HTML 표에서 정답 필드를 읽는다. 값은 칸 안 공백만 하나로 접고 그대로 둔다."""

import re
from pathlib import Path

from bs4 import BeautifulSoup, Tag

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.utils.text import collapse_whitespace


def read_truth(detail_path: Path) -> dict[str, str | None]:
    """저장된 상세 HTML 파일에서 정답을 읽는다.

    Args:
        detail_path: 상세 HTML 파일 경로.

    Returns:
        필드 이름 -> 정답. 없으면 None.
    """
    return parse_truth(detail_path.read_text(encoding="utf-8"))


def parse_truth(html: str) -> dict[str, str | None]:
    """상세 HTML에서 필드 8개의 정답을 읽는다.

    Args:
        html: 청약홈 상세 화면 HTML.

    Returns:
        필드 이름 -> 정답. HTML에 없거나 칸이 비어 있으면 None.
    """
    soup = BeautifulSoup(html, "html.parser")
    values = {
        **_read_main_table(_find_table(soup, "주요정보")),
        **_read_schedule_table(_find_table(soup, "청약일정")),
        **_read_etc_table(_find_table(soup, "기타사항")),
        **_read_move_in_month(soup),
    }
    return {field: values.get(field) for field in FIELDS}


def _find_table(soup: BeautifulSoup, caption: str) -> Tag | None:
    """제목(caption)에 이 글자가 든 표."""
    caption_tag = soup.find("caption", string=re.compile(re.escape(caption)))
    return caption_tag.find_parent("table") if caption_tag else None


def _read_main_table(table: Tag | None) -> dict[str, str | None]:
    """주요정보: 첫 칸이 라벨, 둘째 칸이 값."""
    if table is None:
        return {}
    values: dict[str, str | None] = {}
    for row in table.select("tbody tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) == 2 and (label := _read_cell_text(cells[0])):
            values[label] = _read_cell_text(cells[1])
    return values


def _read_schedule_table(table: Tag | None) -> dict[str, str | None]:
    """청약일정: th가 라벨, 같은 줄 첫 td가 값."""
    if table is None:
        return {}
    values: dict[str, str | None] = {}
    for row in table.select("tbody tr"):
        header, cell = row.find("th"), row.find("td")
        if header and cell and (label := _read_cell_text(header)):
            values[label] = _read_cell_text(cell)
    return values


def _read_etc_table(table: Tag | None) -> dict[str, str | None]:
    """기타사항: thead th가 라벨, tbody 첫 줄에서 같은 순서의 td가 값."""
    if table is None:
        return {}
    labels = [_read_cell_text(header) for header in table.select("thead th")]
    first_row = table.select_one("tbody tr")
    cells = first_row.find_all("td") if first_row else []
    return {
        label: _read_cell_text(cell) for label, cell in zip(labels, cells, strict=False) if label
    }


def _read_move_in_month(soup: BeautifulSoup) -> dict[str, str | None]:
    """입주예정월은 표 밖 안내 문구에 있다."""
    values: dict[str, str | None] = {}
    for item in soup.find_all("li"):
        if matched := re.search(r"입주예정월\s*:\s*(\S+)", item.get_text()):
            values["입주예정월"] = matched.group(1)
    return values


def _read_cell_text(tag: Tag) -> str | None:
    return collapse_whitespace(tag.get_text()) or None
