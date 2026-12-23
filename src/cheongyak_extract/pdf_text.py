"""공고문 PDF에서 쪽마다 텍스트를 뽑는다. 리스트 인덱스 + 1이 쪽 번호다."""

from pathlib import Path

import pymupdf


def read_pages(path: Path, sort: bool = True, tables: bool = False) -> list[str]:
    """쪽마다 텍스트를 뽑는다.

    Args:
        path: PDF 경로.
        sort: True면 위에서 아래로 읽는 순서로 준다. False(pymupdf 기본)는 표 칸 글자를 흩어 놓는다.
        tables: True면 쪽 텍스트 뒤에 그 쪽 `find_tables()` 표를 markdown으로 붙인다.
            표는 머리글과 값이 같은 열에 놓여, 줄 단위 텍스트에서 떨어진 칸을 짝지을 수 있다.

    Returns:
        쪽 순서대로 놓은 텍스트.
    """
    with pymupdf.open(path) as document:
        return [_read_page(page, sort, tables) for page in document]


def _read_page(page: pymupdf.Page, sort: bool, tables: bool) -> str:
    page.remove_rotation()  # 쪽 회전을 걸어 둔 PDF는 풀지 않으면 글자 순서가 어긋난다(2026000184)
    text = page.get_text(sort=sort)
    if not tables:
        return text
    tables_markdown = [table.to_markdown() for table in page.find_tables().tables]
    return text + "".join(f"\n[표]\n{markdown}" for markdown in tables_markdown)


def has_text(path: Path) -> bool:
    """텍스트가 있는 쪽이 하나라도 있으면 True. 첫 쪽을 찾으면 멈춘다(스캔 PDF는 끝까지 읽는다).

    Args:
        path: PDF 경로.

    Returns:
        글자가 있는 쪽이 있으면 True.
    """
    with pymupdf.open(path) as document:
        return any(page.get_text().strip() for page in document)


def find_pdf_problem(path: Path) -> str | None:
    """PDF가 열리지 않는 이유를 찾는다.

    Args:
        path: 확인할 파일.

    Returns:
        열리지 않는 이유. 쪽 수가 1 이상이고 마지막 쪽 텍스트까지 읽히면 None.
    """
    try:
        with pymupdf.open(path) as document:
            if not document.is_pdf:  # pymupdf는 HTML 같은 파일도 문서로 연다
                return "PDF가 아님"
            if len(document) < 1:
                return "쪽 수가 0"
            document[-1].get_text()
    except Exception as error:  # 열기·텍스트 뽑기 실패가 한 가지 예외가 아니다(#146 리뷰 13)
        return f"{type(error).__name__}: {error}"
    return None
