"""청약홈 정답(HTML), 공고문 PDF 값, LLM 값을 파일에서만 읽어 서로 맞춰 본다."""

import json
from dataclasses import dataclass
from pathlib import Path

from cheongyak_extract.errors import ReportFormatError
from cheongyak_extract.evaluate.metrics import WRONG
from cheongyak_extract.evaluate.regex_cells import judge_regex_cells
from cheongyak_extract.evaluate.reports.committed_reports import (
    parse_extract_new_report,
    parse_wrong_cell_values,
)
from cheongyak_extract.evaluate.truth import read_truth
from cheongyak_extract.pdf_text import read_pages
from cheongyak_extract.source_check.judge_file import (
    JudgeFile,
    JudgeResult,
    find_ungrounded_rows,
    pick_judge_rows,
    write_judge_rows,
)
from cheongyak_extract.source_check.reports.judge_report import JudgeReport
from cheongyak_extract.source_check.reports.truth_report import TruthReport
from cheongyak_extract.source_check.truth_cells import (
    CELL_COUNT,
    TruthCell,
    TruthCheckResult,
    match_pdf_labels,
    reread_with_pdf,
)
from cheongyak_extract.utils.files import write_text_file


@dataclass(frozen=True)
class _Sources:
    """파일에서 읽어 맞춘 재료.

    Attributes:
        cells: HTML 값과 PDF 값을 맞춘 칸.
        pages_by_pbno: 공고 번호 -> 쪽별 텍스트.
        llm_values: (공고, 필드) -> LLM이 틀리게 채운 값.
    """

    cells: list[TruthCell]
    pages_by_pbno: dict[str, list[str]]
    llm_values: dict[tuple[str, str], str | None]


class SourceChecker:
    """공고 20건의 HTML 값·PDF 값·LLM 값을 대조한다. 청약홈과 OpenAI에 요청하지 않는다."""

    def __init__(
        self,
        pbnos: list[str],
        raw_dir: Path,
        labels_path: Path,
        extract_new_path: Path,
        cell_count: int = CELL_COUNT,
    ) -> None:
        """읽을 파일을 정한다.

        Args:
            pbnos: 대조할 공고 번호.
            raw_dir: 공고 폴더들이 있는 폴더(data/raw).
            labels_path: PDF에서 읽은 값을 적은 라벨 파일.
            extract_new_path: LLM 결과 리포트(extract-new.md).
            cell_count: 있어야 할 칸 수.
        """
        self.pbnos = pbnos
        self.raw_dir = raw_dir
        self.labels_path = labels_path
        self.extract_new_path = extract_new_path
        self.cell_count = cell_count

    def check_truth(self, report_path: Path) -> TruthCheckResult:
        """HTML 값과 PDF 값을 대조하고, 틀렸다고 센 LLM·정규식 값을 PDF 값으로 다시 읽는다.

        Args:
            report_path: 리포트를 쓸 경로.

        Returns:
            대조한 칸과 다시 읽은 칸.

        Raises:
            ValueError: 라벨이나 리포트를 읽을 수 없거나, 정규식이 건너뛴 공고가 있을 때.
        """
        sources = self._read_sources()
        regex_result = judge_regex_cells(self.pbnos, self.raw_dir)
        if regex_result.skipped:  # 건너뛴 공고의 칸이 말없이 빠지면 합계가 실제보다 작게 나온다
            skipped = [(notice.pbno, notice.reason) for notice in regex_result.skipped]
            raise ValueError(f"정규식이 건너뛴 공고가 있다: {skipped}")
        regex_values = {
            (cell.pbno, cell.field): cell.value
            for cell in regex_result.cells
            if cell.state == WRONG
        }
        result = TruthCheckResult(
            cells=sources.cells,
            llm=reread_with_pdf(sources.cells, sources.llm_values),
            regex=reread_with_pdf(sources.cells, regex_values),
        )
        write_text_file(report_path, TruthReport(result).render())
        return result

    def judge_sources(self, judge_path: Path, report_path: Path) -> JudgeResult:
        """세 값이 하나라도 다른 칸을 골라 jw 판정과 함께 리포트를 쓴다.

        판정 파일이 없으면 만들고, 있으면 jw 칸을 읽기만 한다. 파일에는 있는데 정규화로
        같아져 이번에 안 고른 칸은 파일에 그대로 두고 리포트에만 적는다.

        Args:
            judge_path: jw가 채우는 판정 파일.
            report_path: 리포트를 쓸 경로.

        Returns:
            판정할 칸과 빠진 칸.

        Raises:
            ValueError: 라벨·리포트·판정 파일을 읽을 수 없거나 서로 맞지 않을 때.
        """
        sources = self._read_sources()
        picked = pick_judge_rows(sources.cells, sources.llm_values)
        if judge_path.exists():
            judge_file = JudgeFile.read(judge_path)
            rows = judge_file.attach_verdicts(picked)
            dropped = judge_file.find_dropped_rows(sources.cells, sources.llm_values, picked)
        else:
            write_judge_rows(judge_path, picked)
            rows, dropped = picked, []
        ungrounded = find_ungrounded_rows(rows, sources.pages_by_pbno)
        result = JudgeResult(rows, len(sources.cells), ungrounded, dropped)
        write_text_file(report_path, JudgeReport(result).render())
        return result

    def _read_sources(self) -> _Sources:
        """라벨, 공고별 정답과 쪽별 텍스트, LLM 추출값을 읽는다."""
        labels = json.loads(self.labels_path.read_text(encoding="utf-8"))
        truths = {pbno: read_truth(self.raw_dir / pbno / "detail.html") for pbno in self.pbnos}
        pages_by_pbno = {
            pbno: read_pages(self.raw_dir / pbno / "notice.pdf") for pbno in self.pbnos
        }
        cells = match_pdf_labels(labels, truths, pages_by_pbno, cell_count=self.cell_count)
        extract_new_markdown = self.extract_new_path.read_text(encoding="utf-8")
        wrong_cells = parse_extract_new_report(extract_new_markdown).wrong_cells
        llm_values = parse_wrong_cell_values(extract_new_markdown)
        if set(llm_values) != wrong_cells:
            raise ReportFormatError(
                "틀리게 채운 칸 표를 두 방식으로 읽은 결과가 다르다"
                "(행이 빠졌거나 표 서식이 바뀌었다)"
            )
        return _Sources(cells, pages_by_pbno, llm_values)
