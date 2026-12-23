"""청약홈 정답과 공고문 PDF 값을 대조한 리포트(reports/truth-check.md)."""

from collections import Counter

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.source_check.truth_cells import (
    CAUSES,
    NO_CAUSE,
    RereadCell,
    TruthCheckResult,
    find_cause,
)
from cheongyak_extract.utils.markdown import format_ratio, render_table


class TruthReport:
    """대조 결과를 markdown으로 쓴다."""

    def __init__(self, result: TruthCheckResult, fields: tuple[str, ...] = FIELDS) -> None:
        """리포트에 쓸 것을 받아 둔다.

        Args:
            result: 대조 결과.
            fields: 필드별 표에 쓸 필드.
        """
        self._result = result
        self._fields = fields
        self._cells = result.cells
        self._different = [cell for cell in self._cells if not cell.is_same]
        self._ungrounded = [cell for cell in self._cells if cell.is_ungrounded]
        self._cause_counts = Counter(find_cause(cell.note) for cell in self._different)

    def render(self) -> str:
        """합계, 원인, 필드별, 같지 않은 칸, 다시 읽은 점수 순서로 쓴다."""
        return "".join(
            (
                self._render_totals(),
                self._render_causes(),
                self._render_fields(),
                self._render_different_cells(),
                self._render_ungrounded_cells(),
                self._render_reread_cells(),
            )
        )

    def _render_totals(self) -> str:
        notice_count = len({cell.pbno for cell in self._cells})
        return (
            "# 청약홈 정답과 공고문 PDF 값 대조\n\n"
            f"공고 {notice_count}건 · 칸 {len(self._cells)}개. "
            "청약홈 정답은 상세 HTML(`truth.parse_truth`), "
            "PDF 값은 `labels/pdf-values-20.json`이다. "
            "청약홈과 OpenAI에 요청하지 않았다.\n\n"
            f"- 정규화 뒤 같은 칸: {format_ratio(self._count_same(), len(self._cells))}\n"
            f"- 근거를 그 쪽에서 못 찾은 칸: {len(self._ungrounded)}\n\n"
        )

    def _render_causes(self) -> str:
        rows = [(cause, self._cause_counts[cause]) for cause in CAUSES]
        if self._cause_counts[NO_CAUSE]:
            rows.append((NO_CAUSE, self._cause_counts[NO_CAUSE]))
        lenient_count = self._count_same() + self._cause_counts["표기 차이"]
        return (
            f"같지 않은 칸의 원인:\n\n{render_table(('원인', '칸 수'), rows)}"
            "\n참고: 표기 차이를 같은 칸으로 쳤을 때: "
            f"{format_ratio(lenient_count, len(self._cells))}. 본 수치를 대신하지 않는다.\n\n"
        )

    def _render_fields(self) -> str:
        rows = []
        for name in self._fields:
            is_same_flags = [cell.is_same for cell in self._cells if cell.field == name]
            rows.append((name, len(is_same_flags), sum(is_same_flags)))
        return f"필드별 같은 칸:\n\n{render_table(('필드', '칸', '같은 칸'), rows)}"

    def _render_different_cells(self) -> str:
        rows = [
            (cell.pbno, cell.field, cell.html, cell.pdf, cell.page, cell.note)
            for cell in self._different
        ]
        headers = ("공고", "필드", "HTML 값", "PDF 값", "쪽", "note")
        table = render_table(headers, rows) if rows else "없음\n"
        return f"\n같지 않은 칸 {len(rows)}개:\n\n{table}"

    def _render_ungrounded_cells(self) -> str:
        if not self._ungrounded:
            return ""
        rows = [(cell.pbno, cell.field, cell.page, cell.quote) for cell in self._ungrounded]
        table = render_table(("공고", "필드", "쪽", "quote"), rows)
        return f"\n근거를 그 쪽에서 못 찾은 칸:\n\n{table}"

    def _render_reread_cells(self) -> str:
        """정답과 달라 틀렸다고 센 칸이 PDF 값으로는 맞는지 본다."""
        llm, regex = self._result.llm, self._result.regex
        return (
            "\n## LLM·정규식 점수를 PDF 값으로 다시 읽기\n\n"
            "정답과 다른 값으로 채운 칸의 추출값이 PDF 값과 정규화 뒤 같은지 본다. "
            "eval의 정답은 바꾸지 않았다.\n\n"
            f"#147 LLM이 정답과 다른 값으로 채운 {len(llm)}칸:\n\n{_render_reread_table(llm)}"
            f"\n#150 정규식이 정답과 다른 값으로 채운 {len(regex)}칸:\n\n"
            f"{_render_reread_table(regex)}"
            f"\n- LLM {len(llm)}칸 중 PDF 값과 같은 칸 {sum(cell.is_same for cell in llm)}\n"
            f"- 정규식 {len(regex)}칸 중 PDF 값과 같은 칸 "
            f"{sum(cell.is_same for cell in regex)}\n"
        )

    def _count_same(self) -> int:
        return len(self._cells) - len(self._different)


def _render_reread_table(cells: list[RereadCell]) -> str:
    if not cells:
        return "없음\n"
    rows = [
        (cell.pbno, cell.field, cell.value, cell.pdf, "같음" if cell.is_same else "다름")
        for cell in cells
    ]
    return render_table(("공고", "필드", "추출값", "PDF 값", "PDF 값과"), rows)
