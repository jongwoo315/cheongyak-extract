"""data/raw/를 읽기만 해서 수집된 공고와 문제가 있는 공고를 센다. 청약홈에 요청하지 않는다."""

from dataclasses import dataclass, field
from pathlib import Path

from cheongyak_extract.collect.listing import find_attachment_urls
from cheongyak_extract.models import SkippedNotice
from cheongyak_extract.pdf_text import find_pdf_problem
from cheongyak_extract.utils.files import write_text_file


@dataclass(frozen=True)
class RawDirSummary:
    """data/raw/에 있는 공고를 상태별로 나눈 것.

    Attributes:
        dir_count: 공고 폴더 수.
        collected: detail.html이 있고 notice.pdf가 열리는 공고(#151 설계 §「수집됐다」).
        unreadable: notice.pdf가 있는데 열리지 않는 공고와 이유.
        no_pdf: notice.pdf가 없는 공고와, 상세에 공고문 링크가 있는지.
        no_detail: notice.pdf는 열리는데 detail.html이 없는 공고.
    """

    dir_count: int
    collected: list[str] = field(default_factory=list)
    unreadable: list[SkippedNotice] = field(default_factory=list)
    no_pdf: list[SkippedNotice] = field(default_factory=list)
    no_detail: list[str] = field(default_factory=list)


def check_raw_dir(raw_dir: Path, report_path: Path) -> RawDirSummary:
    """data/raw/를 확인하고 결과를 리포트로 쓴다.

    Args:
        raw_dir: 받은 공고가 있는 폴더.
        report_path: 리포트를 쓸 경로.

    Returns:
        상태별로 나눈 공고.
    """
    summary = summarize_raw_dir(raw_dir)
    write_text_file(report_path, render_summary(summary))
    return summary


def summarize_raw_dir(raw_dir: Path) -> RawDirSummary:
    """raw_dir 아래 공고 폴더를 하나씩 열어 상태별로 나눈다. 폴더가 없으면 빈 결과다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).

    Returns:
        상태별로 나눈 공고.
    """
    notice_dirs = (
        sorted(path for path in raw_dir.iterdir() if path.is_dir()) if raw_dir.is_dir() else []
    )
    summary = RawDirSummary(len(notice_dirs))
    for notice_dir in notice_dirs:
        pbno = notice_dir.name
        has_detail = (notice_dir / "detail.html").exists()
        if not (notice_dir / "notice.pdf").exists():
            summary.no_pdf.append(SkippedNotice(pbno, _explain_missing_pdf(notice_dir)))
        elif problem := find_pdf_problem(notice_dir / "notice.pdf"):
            summary.unreadable.append(SkippedNotice(pbno, problem))
        elif has_detail:
            summary.collected.append(pbno)
        else:
            summary.no_detail.append(pbno)
    return summary


def _explain_missing_pdf(notice_dir: Path) -> str:
    detail_path = notice_dir / "detail.html"
    if not detail_path.exists():
        return "detail.html 없음"
    has_link = bool(find_attachment_urls(detail_path.read_text(encoding="utf-8")))
    return f"상세에 공고문 링크 {'있음' if has_link else '없음'}"


def render_summary(summary: RawDirSummary) -> str:
    """상태별 공고 수와 문제가 있는 공고 표를 markdown으로 만든다.

    Args:
        summary: 상태별로 나눈 공고.

    Returns:
        리포트 글.
    """
    lines = [
        "# data/raw 확인",
        "",
        f"- 공고 디렉터리 {summary.dir_count}개",
        f"- 수집된 공고 {len(summary.collected)}건 (detail.html이 있고 notice.pdf가 열린다)",
        f"- 열리지 않는 PDF {len(summary.unreadable)}건",
        f"- PDF가 없는 공고 {len(summary.no_pdf)}건",
    ]
    if summary.no_detail:
        lines.append(f"- PDF는 열리는데 detail.html이 없는 공고 {len(summary.no_detail)}건")
    lines += ["", "## 열리지 않는 PDF", "", *_render_reason_table(summary.unreadable)]
    lines += ["", "## PDF가 없는 공고", "", *_render_reason_table(summary.no_pdf)]
    if summary.no_detail:
        lines += ["", "## detail.html이 없는 공고", "", " ".join(summary.no_detail)]
    return "\n".join(lines) + "\n"


def _render_reason_table(notices: list[SkippedNotice]) -> list[str]:
    if not notices:
        return ["없음"]
    # utils의 render_table과 달리 이유에 든 `|`와 줄바꿈을 바꾸지 않고 그대로 쓴다
    rows = [f"| {notice.pbno} | {notice.reason} |" for notice in notices]
    return ["| 공고 | 이유 |", "| --- | --- |", *rows]
