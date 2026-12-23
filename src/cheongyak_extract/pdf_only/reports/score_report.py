"""PDF에만 적힌 필드의 점수 리포트."""

from cheongyak_extract.constants import PDF_FIELDS, RESIDENT
from cheongyak_extract.pdf_only.reports.label_report import render_problem_table
from cheongyak_extract.pdf_only.scores import (
    BLANK,
    NULL_BLANK,
    NULL_FILLED,
    OTHER,
    RIGHT,
    PdfEvalResult,
    ScoredCell,
)
from cheongyak_extract.utils.markdown import format_count_share, render_table

# 거주지를 읽은 곳: 규칙 1·2·3 중 어느 묶음만 줬나, 셋 다 못 찾아 전체 텍스트를 줬나
FROM_RULE = {1: "묶음(규칙 1)", 2: "묶음(규칙 2)", 3: "묶음(규칙 3)"}
FROM_WHOLE = "전체"
_FILLED_STATES = (RIGHT, BLANK, OTHER)  # 정답에 값이 있는 칸
_NULL_STATES = (NULL_BLANK, NULL_FILLED)  # 정답이 null인 칸


class ScoreReport:
    """정답 파일 하나를 잰 결과를 markdown으로 쓴다."""

    def __init__(self, set_name: str, model: str | None, result: PdfEvalResult) -> None:
        """리포트에 쓸 것을 받아 둔다.

        Args:
            set_name: tune이나 test.
            model: 모델 이름. 모르면 None.
            result: 잰 결과.
        """
        self._set_name = set_name
        self._model = model
        self._result = result
        self._cells = result.cells

    def render(self) -> str:
        """합계, 거주지 출처별, 필드별, 맞지 않은 칸, 토큰, 정답 문제, 건너뛴 공고 순서로 쓴다."""
        return "".join(
            (
                self._render_title(),
                self._render_state_totals(),
                self._render_resident_sources(),
                self._render_fields(),
                self._render_wrong_cells(),
                f"\n입력 토큰 합계: {self._result.input_tokens:,}\n",
                self._render_flagged_labels(),
                self._render_skipped(),
            )
        )

    def _render_title(self) -> str:
        kind = "다듬는" if self._set_name == "tune" else "재는"
        notice_count = len({cell.pbno for cell in self._cells})
        model = f" · 모델 {self._model}" if self._model else ""
        return (
            f"# 세 필드 LLM 추출 — {kind} 공고 ({self._set_name})\n\n"
            f"공고 {notice_count}건 · 칸 {len(self._cells)}개{model}\n\n"
        )

    def _render_state_totals(self) -> str:
        filled = [cell for cell in self._cells if cell.truth is not None]
        nulls = [cell for cell in self._cells if cell.truth is None]
        return (
            f"정답에 값이 있는 칸 {len(filled)}개 중:\n\n"
            f"{_render_state_table(filled, _FILLED_STATES)}"
            f"\n정답이 null인 칸 {len(nulls)}개 중:\n\n"
            f"{_render_state_table(nulls, _NULL_STATES)}"
        )

    def _render_resident_sources(self) -> str:
        """거주지 칸을 출처별로 센다. 값 있는 칸 중 비율은 앞 셋, null인 칸 중 비율은 뒤 둘."""
        resident_cells = [cell for cell in self._cells if cell.field == RESIDENT]
        if not resident_cells:
            return ""
        rows = []
        for source in (*FROM_RULE.values(), FROM_WHOLE):
            source_cells = [cell for cell in resident_cells if cell.source == source]
            filled = [cell for cell in source_cells if cell.truth is not None]
            nulls = [cell for cell in source_cells if cell.truth is None]
            filled_shares = _format_state_shares(filled, _FILLED_STATES)
            null_shares = _format_state_shares(nulls, _NULL_STATES)
            rows.append((source, len(source_cells), *filled_shares, *null_shares))
        table = render_table(("출처", "칸", *_FILLED_STATES, *_NULL_STATES), rows)
        sum_off_count = sum(cell.is_sum_off for cell in resident_cells)
        return (
            f"\n거주지 칸 {len(resident_cells)}개를 읽은 곳(출처)별로 센다:\n\n{table}"
            f"\nLLM 값의 %를 더하면 100이 아닌 거주지 칸 {sum_off_count}개\n"
        )

    def _render_fields(self) -> str:
        headers = (
            "필드",
            "값 있는 칸",
            "맞음",
            "비움",
            "다른 값",
            "null 칸",
            "null에 비움",
            "null에 값을 채움",
        )
        rows = []
        for name in PDF_FIELDS:
            states = [cell.state for cell in self._cells if cell.field == name]
            if states:
                filled_counts = [states.count(state) for state in _FILLED_STATES]
                null_counts = [states.count(state) for state in _NULL_STATES]
                rows.append(
                    (name, sum(filled_counts), *filled_counts, sum(null_counts), *null_counts)
                )
        return f"\n필드별:\n\n{render_table(headers, rows)}"

    def _render_wrong_cells(self) -> str:
        headers = (
            "공고",
            "필드",
            "정답 값",
            "LLM 값",
            "LLM 근거",
            "정답 쪽",
            "LLM 쪽",
            "출처",
            "합 100 아님",
            "상태",
            "비운 이유",
        )
        rows = [
            (
                cell.pbno,
                cell.field,
                cell.truth,
                cell.value,
                cell.evidence,
                cell.truth_page,
                cell.page,
                cell.source,
                "예" if cell.is_sum_off else None,
                cell.state,
                cell.blank_reason,
            )
            for cell in self._cells
            if cell.state not in (RIGHT, NULL_BLANK)
        ]
        table = render_table(headers, rows) if rows else "없음\n"
        return f"\n맞지 않은 칸 {len(rows)}개:\n\n{table}"

    def _render_flagged_labels(self) -> str:
        flagged = self._result.flagged_labels
        if not flagged:
            return ""
        return f"\n정답 검사에 걸린 칸 {len(flagged)}개:\n\n{render_problem_table(flagged)}"

    def _render_skipped(self) -> str:
        if not self._result.skipped:
            return ""
        lines = [f"- {notice.pbno}: {notice.reason}\n" for notice in self._result.skipped]
        return f"\n건너뛴 공고:\n\n{''.join(lines)}"


def _render_state_table(cells: list[ScoredCell], states: tuple[str, ...]) -> str:
    rows = list(zip(states, _format_state_shares(cells, states), strict=True))
    return render_table(("상태", "칸 수 (비율)"), rows)


def _format_state_shares(cells: list[ScoredCell], states: tuple[str, ...]) -> list[str]:
    """상태마다 칸 수와 비율. 분모는 cells 전부다."""
    cell_states = [cell.state for cell in cells]
    return [format_count_share(cell_states.count(state), len(cells)) for state in states]
