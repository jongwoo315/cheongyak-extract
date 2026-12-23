"""수동 정답 파일 둘을 검사한 요약(reports/pdf-labels.md)."""

from collections import Counter
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

from cheongyak_extract.constants import PDF_FIELDS, RESALE, RESIDENT
from cheongyak_extract.pdf_only.labels import (
    TEST_SET,
    TUNE_SET,
    LabelCell,
    LabelFile,
    load_label_file,
)
from cheongyak_extract.pdf_only.resident_block import ResidentBlockFinder, RuleLineCounts
from cheongyak_extract.pdf_only.samples import list_readable_pbnos
from cheongyak_extract.pdf_text import read_pages
from cheongyak_extract.utils.files import write_text_file
from cheongyak_extract.utils.markdown import render_table


@dataclass(frozen=True)
class WholeTextNotice:
    """세 규칙 모두 거주지 묶음을 못 찾아 PDF 전체를 LLM에 넘기는 공고.

    Attributes:
        pbno: 공고 번호.
        line_counts: 세 규칙이 찾는 줄이 sort=True 텍스트에 몇 줄 있나.
        unsorted_rule: sort=False 텍스트로 찾은 묶음의 규칙. 못 찾으면 None.
    """

    pbno: str
    line_counts: RuleLineCounts
    unsorted_rule: int | None


def check_pdf_labels(
    raw_dir: Path, tune_path: Path, test_path: Path, report_path: Path
) -> list[LabelCell]:
    """정답 파일 둘을 검사하고 요약을 쓴다. LLM을 부르지 않는다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).
        tune_path: 기존 50건 세 필드의 정답 파일.
        test_path: 새 30건 거주지의 정답 파일.
        report_path: 요약을 쓸 경로.

    Returns:
        두 파일의 정답 칸.

    Raises:
        LabelFileError: 정답 파일 구조가 틀렸을 때.
    """
    readable_pbnos = list_readable_pbnos(raw_dir)
    label_files = [
        load_label_file(raw_dir, path, label_set, readable_pbnos=readable_pbnos)
        for path, label_set in ((tune_path, TUNE_SET), (test_path, TEST_SET))
    ]
    write_label_report(raw_dir, readable_pbnos, label_files, report_path)
    return list(chain.from_iterable(label_file.cells for label_file in label_files))


def write_label_report(
    raw_dir: Path, readable_pbnos: list[str], label_files: list[LabelFile], report_path: Path
) -> None:
    """모든 공고에서 거주지 묶음을 찾아 보고 요약을 파일로 쓴다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).
        readable_pbnos: PDF에 텍스트가 있는 공고 번호.
        label_files: 검사를 마친 정답 파일.
        report_path: 요약을 쓸 경로.
    """
    # 정답 파일에 든 공고는 이미 읽었으므로 다시 읽지 않는다
    labelled_pages: dict[str, list[str]] = {}
    for label_file in label_files:
        labelled_pages.update(label_file.pages_by_pbno)
    rule_by_pbno: dict[str, int | None] = {}
    whole_text_notices: list[WholeTextNotice] = []
    for pbno in readable_pbnos:
        pdf_path = raw_dir / pbno / "notice.pdf"
        pages = labelled_pages[pbno] if pbno in labelled_pages else read_pages(pdf_path)
        finder = ResidentBlockFinder(pages)
        block = finder.find()
        rule_by_pbno[pbno] = block.rule if block else None
        if block is None:
            unsorted_block = ResidentBlockFinder(read_pages(pdf_path, sort=False)).find()
            unsorted_rule = unsorted_block.rule if unsorted_block else None
            whole_text_notices.append(
                WholeTextNotice(pbno, finder.count_rule_lines(), unsorted_rule)
            )
    report = LabelReport(label_files, rule_by_pbno, whole_text_notices)
    write_text_file(report_path, report.render())


class LabelReport:
    """정답 파일 요약을 markdown으로 쓴다."""

    def __init__(
        self,
        label_files: list[LabelFile],
        rule_by_pbno: dict[str, int | None],
        whole_text_notices: list[WholeTextNotice],
    ) -> None:
        """요약에 쓸 것을 받아 둔다.

        Args:
            label_files: 검사를 마친 정답 파일.
            rule_by_pbno: PDF 텍스트가 있는 공고 -> 코드가 고른 규칙. 묶음을 못 찾으면 None.
            whole_text_notices: 묶음을 못 찾은 공고.
        """
        self._label_files = label_files
        self._rule_by_pbno = rule_by_pbno
        self._whole_text_notices = whole_text_notices
        self._cells = list(chain.from_iterable(label_file.cells for label_file in label_files))
        self._flagged = [cell for cell in self._cells if cell.problems]

    def render(self) -> str:
        """요약 전체를 쓴다."""
        paths = ", ".join(f"`{label_file.path.as_posix()}`" for label_file in self._label_files)
        return (
            "# 수동 정답 요약 (PDF에만 있는 필드 3개)\n\n"
            f"정답 파일은 {paths}이다. 청약홈과 OpenAI에 요청하지 않았다.\n\n"
            f"{self._render_files()}\n"
            f"{self._render_totals()}\n"
            f"{self._render_fields()}"
            "\n검사에 걸린 칸의 사유별 수(한 칸이 여러 사유에 걸릴 수 있다):\n\n"
            f"{self._render_problem_counts()}"
            f"{self._render_resident_rules()}"
            f"\n검사에 걸린 칸 {len(self._flagged)}개:\n\n"
            f"{render_problem_table(self._flagged)}"
            f"{self._render_whole_text_notices()}"
            f"{self._render_null_notes()}"
        )

    def _render_files(self) -> str:
        rows = [
            (
                label_file.path.as_posix(),
                len({cell.pbno for cell in label_file.cells}),
                len(label_file.cells),
                *_count_labels(label_file.cells),
            )
            for label_file in self._label_files
        ]
        return render_table(
            ("정답 파일", "공고", "칸", "값 있는 칸", "null 칸", "검사에 걸린 칸"), rows
        )

    def _render_totals(self) -> str:
        filled, null, flagged = _count_labels(self._cells)
        joined_resale = sum(
            cell.field == RESALE and "," in (cell.value or "") for cell in self._cells
        )
        rule_counts = Counter(rule for rule in self._rule_by_pbno.values() if rule is not None)
        notices_by_rule = " · ".join(f"규칙 {rule} {rule_counts[rule]}건" for rule in (1, 2, 3))
        whole_pbnos = ", ".join(notice.pbno for notice in self._whole_text_notices)
        labelled_pbnos = set(
            chain.from_iterable(label_file.pages_by_pbno for label_file in self._label_files)
        )
        with_block = sum(self._has_block(pbno) for pbno in labelled_pbnos)
        return (
            f"- 값이 있는 칸 {filled}개, null 칸 {null}개\n"
            f"- 정답 검사에 걸린 칸 {flagged}개\n"
            f"- 주택형마다 전매제한이 달라 `,`로 이은 칸 {joined_resale}개\n"
            f"- PDF 텍스트가 있는 공고 {len(self._rule_by_pbno)}건 중 "
            f"묶음을 찾은 공고 {rule_counts.total()}건: {notices_by_rule}\n"
            "- 세 규칙 모두 묶음을 못 찾아 PDF 전체를 넘기는 공고 "
            f"{len(self._whole_text_notices)}건{': ' if whole_pbnos else ''}{whole_pbnos}\n"
            f"- 정답 파일의 공고 {len(labelled_pbnos)}건 중 묶음이 있는 공고 {with_block}건"
            f", 없는 공고 {len(labelled_pbnos) - with_block}건\n"
        )

    def _has_block(self, pbno: str) -> bool:
        return self._rule_by_pbno.get(pbno) is not None

    def _render_fields(self) -> str:
        rows = []
        for name in PDF_FIELDS:
            field_cells = [cell for cell in self._cells if cell.field == name]
            if field_cells:
                rows.append((name, *_count_labels(field_cells)))
        return render_table(("필드", "값 있는 칸", "null 칸", "검사에 걸린 칸"), rows)

    def _render_problem_counts(self) -> str:
        # 「숫자가 quote에 없음: 150」은 숫자와 상관없이 한 사유로 센다
        counts = Counter(
            problem.split(":")[0]
            for problem in chain.from_iterable(cell.problems for cell in self._flagged)
        )
        return render_table(("사유", "칸 수"), sorted(counts.items())) if counts else "없음\n"

    def _render_resident_rules(self) -> str:
        resident_cells = [cell for cell in self._cells if cell.field == RESIDENT]
        counts = Counter(cell.rule for cell in resident_cells if cell.value is not None)
        table = render_table(
            ("코드가 고른 규칙", "칸 수"),
            [
                ("1 일반공급 ①지역 묶음", counts[1]),
                ("2 지역우선 공급기준 표", counts[2]),
                ("3 해당지역 우선 문장", counts[3]),
                ("묶음 없음 (전체 텍스트를 준다)", counts[None]),
                ("null (읽은 곳이 없다)", len(resident_cells) - counts.total()),
            ],
        )
        return (
            f"\n거주지 정답 {len(resident_cells)}칸을 "
            f"코드가 고른 규칙 1·2·3 중 어느 것으로 읽나:\n\n{table}"
        )

    def _render_whole_text_notices(self) -> str:
        """묶음이 없는 공고마다 세 규칙이 찾는 줄이 몇 줄 있나. 그런 공고가 없으면 빈 문자열."""
        if not self._whole_text_notices:
            return ""
        rows = []
        for notice in self._whole_text_notices:
            counts = notice.line_counts
            lines = (
                f"순위 줄 {counts.rank_lines} · ①지역 줄 {counts.area_lines} · "
                f"제목 줄 {counts.title_lines} · 문장 {counts.sentences}"
            )
            unsorted_rule = f"규칙 {notice.unsorted_rule}" if notice.unsorted_rule else "없음"
            rows.append((notice.pbno, lines, unsorted_rule))
        table = render_table(
            ("공고", "sort=True 텍스트의 줄 수", "sort=False 텍스트에서 찾은 규칙"), rows
        )
        return (
            "\n전체를 넘기는 공고의 텍스트에서 세 규칙이 찾는 줄(sort=True: 읽는 순서 텍스트, "
            f"sort=False: pymupdf 기본 텍스트):\n\n{table}"
        )

    def _render_null_notes(self) -> str:
        rows = [(cell.pbno, cell.field, cell.note) for cell in self._cells if cell.value is None]
        table = render_table(("공고", "필드", "note"), rows)
        return f"\nnull 칸 {len(rows)}개의 note (찾아본 쪽):\n\n{table}"


def render_problem_table(flagged: list[LabelCell]) -> str:
    """정답 검사에 걸린 칸을 한 줄씩 쓴다. 없으면 「없음」이라고 쓴다.

    Args:
        flagged: 검사에 걸린 칸.

    Returns:
        markdown 표.
    """
    if not flagged:
        return "없음\n"
    rows = [
        (
            cell.pbno,
            cell.field,
            cell.page,
            cell.block_page,
            cell.rule,
            "; ".join(cell.problems),
            cell.quote,
        )
        for cell in flagged
    ]
    return render_table(
        ("공고", "필드", "정답 쪽", "묶음 쪽", "묶음 규칙", "이유", "정답 quote"), rows
    )


def _count_labels(cells: list[LabelCell]) -> tuple[int, int, int]:
    """(값 있는 칸, null 칸, 검사에 걸린 칸)."""
    filled = sum(cell.value is not None for cell in cells)
    return filled, len(cells) - filled, sum(bool(cell.problems) for cell in cells)
