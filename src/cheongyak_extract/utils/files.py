"""리포트 파일 쓰기."""

from pathlib import Path


def write_text_file(path: Path, text: str) -> None:
    """상위 폴더가 없으면 만들고 UTF-8로 쓴다.

    Args:
        path: 쓸 파일 경로.
        text: 파일 내용.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
