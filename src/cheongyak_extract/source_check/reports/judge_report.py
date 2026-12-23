"""HTML과 PDF 중 어느 쪽 값이 맞는지 jw 판정을 모은 리포트(reports/source-judge.md)."""

from collections import Counter

from cheongyak_extract.constants import FIELDS, INCOME, PDF_FIELDS, RESALE, RESIDENT
from cheongyak_extract.source_check.judge_file import VERDICTS, JudgeResult
from cheongyak_extract.utils.markdown import format_ratio, render_table

PENDING = "판정 전"
_NONE = "없음\n"
# #152 리포트에서 옮긴 표. (필드, 정답 있는 칸, LLM이 맞힌 칸, 대상, 출처).
# 정답은 구현 루프가 PDF를 읽고 적었다
_PDF_ONLY_SCORES = (
    (RESALE, 47, 47, "기존 50건", "reports/pdf-fields-tune-2.md"),
    (RESIDENT, 49, 48, "기존 50건", "reports/pdf-fields-tune-2.md"),
    (RESIDENT, 30, 29, "새 30건", "reports/pdf-resident-test.md"),
    (INCOME, 46, 42, "기존 50건", "reports/pdf-fields-tune-2.md"),
)


class JudgeReport:
    """판정할 칸과 jw 판정을 markdown으로 쓴다."""

    def __init__(self, result: JudgeResult, fields: tuple[str, ...] = FIELDS) -> None:
        """리포트에 쓸 것을 받아 둔다.

        Args:
            result: 판정할 칸과 빠진 칸.
            fields: 필드별 표에 쓸 필드.
        """
        self._result = result
        self._fields = fields
        self._rows = result.rows
        self._same_count = result.total - len(result.rows)
        self._verdict_counts = Counter(row.jw or PENDING for row in result.rows)
        self._pending_count = self._verdict_counts[PENDING]

    def render(self) -> str:
        """합계, 판정할 칸, 빠진 칸, 판정별 칸 수, HTML에 없는 필드 순서로 쓴다."""
        return "".join(
            (
                self._render_introduction(),
                self._render_totals(),
                self._render_rows(),
                self._render_dropped_rows(),
                self._render_fields(),
                self._render_ungrounded_rows(),
                self._render_verdict_counts(),
                self._render_method_totals(),
                self._render_pdf_only_fields(),
            )
        )

    def _render_introduction(self) -> str:
        pending_notice = ""
        if self._pending_count:
            pending_notice = (
                f"**jw 판정 전.** `판정 전` {self._pending_count}칸이 남아 있어 "
                "방식별 합계를 쓰지 않는다. "
                "`labels/source-judge.json`의 `jw` 칸을 채운 뒤 `judge-source`를 다시 돌린다.\n\n"
            )
        return (
            "# 청약홈 HTML과 공고문 PDF 중 어느 쪽 값이 맞는지\n\n"
            "HTML 값은 상세 HTML(`truth.parse_truth`), PDF 값은 `labels/pdf-values-20.json`, "
            "LLM 값은 `reports/extract-new.md`의 틀리게 채운 칸 표다. "
            "표에 없는 칸은 HTML 값과 같다고 본다. "
            "청약홈과 OpenAI에 요청하지 않았다.\n\n"
            "가정: 세 값이 모두 같은 칸은 두 방식 모두 맞다고 본다. "
            f"이 가정이 들어간 칸은 같은 칸 {self._same_count}/{self._result.total}이다.\n\n"
            f"{pending_notice}"
        )

    def _render_totals(self) -> str:
        total, dropped = self._result.total, self._result.dropped
        dropped_line = f"  - 그중 판정 파일에서 빠진 칸 {len(dropped)} (아래 절)\n"
        missing_count = sum(row.has_missing_material for row in self._rows)
        return (
            f"- 같은 칸 {format_ratio(self._same_count, total)}\n"
            f"{dropped_line if dropped else ''}"
            f"- 판정할 칸 {format_ratio(len(self._rows), total)}\n"
            f"- 재료(HTML 값·PDF 값·근거 줄·쪽·LLM 값)가 빠진 칸: {missing_count}\n"
            f"- 근거 줄을 그 쪽에서 못 찾은 칸: {len(self._result.ungrounded)}\n\n"
        )

    def _render_rows(self) -> str:
        headers = ("공고", "필드", "HTML 값", "PDF 값", "쪽", "LLM 값", "jw 판정")
        rows = [
            (row.pbno, row.field, row.html, row.pdf, row.page, row.llm, row.jw or PENDING)
            for row in self._rows
        ]
        return f"## 판정할 칸\n\n{render_table(headers, rows) if rows else _NONE}"

    def _render_dropped_rows(self) -> str:
        title = "\n## 정규화로 같아져 판정할 칸에서 빠진 칸\n\n"
        if not self._result.dropped:
            return f"{title}{_NONE}"
        rows = [
            (row.pbno, row.field, row.html, row.pdf, row.jw or PENDING)
            for row in self._result.dropped
        ]
        return (
            f"{title}`labels/source-judge.json`에 jw 판정이 남아 있지만, "
            "정규화 뒤 HTML 값·PDF 값·"
            "LLM 값이 같아져 이번에 고르지 않은 칸이다. 파일의 판정은 지우지 않았고, "
            "방식별 합계에서는 세 값이 같은 칸으로 센다.\n\n"
            f"{render_table(('공고', '필드', 'HTML 값', 'PDF 값', 'jw 판정'), rows)}"
        )

    def _render_fields(self) -> str:
        counts = Counter(row.field for row in self._rows)
        table = render_table(("필드", "판정할 칸"), [(name, counts[name]) for name in self._fields])
        return f"\n필드별 판정할 칸:\n\n{table}"

    def _render_ungrounded_rows(self) -> str:
        if not self._result.ungrounded:
            return ""
        rows = [(row.pbno, row.field, row.page, row.quote) for row in self._result.ungrounded]
        table = render_table(("공고", "필드", "쪽", "quote"), rows)
        return f"\n근거 줄을 그 쪽에서 못 찾은 칸:\n\n{table}"

    def _render_verdict_counts(self) -> str:
        rows = [(verdict, self._verdict_counts[verdict]) for verdict in (*VERDICTS, PENDING)]
        return f"\n## jw 판정별 칸 수\n\n{render_table(('jw 판정', '칸 수'), rows)}"

    def _render_method_totals(self) -> str:
        """방식별로 맞는 칸 수. 판정이 남았거나 근거 줄을 못 찾은 칸이 있으면 쓰지 않는다."""
        if self._pending_count:
            return ""
        if self._result.ungrounded:
            return (
                "\n근거 줄을 못 찾은 칸이 있어 방식별 합계를 쓰지 않는다. "
                "위 표의 쪽과 quote를 고친 뒤 다시 돌린다.\n"
            )
        lines = []
        for method in ("HTML", "PDF"):
            right_count = (
                self._same_count + self._verdict_counts[method] + self._verdict_counts["둘 다"]
            )
            ratio = format_ratio(right_count, self._result.total)
            lines.append(f"- {method} 쪽이 맞는 값을 가진 칸: {ratio}\n")
        return (
            "\n방식별로 맞는 값을 가진 칸(같은 칸 + 그 방식이거나 `둘 다`로 판정한 칸):\n\n"
            f"{''.join(lines)}- `둘 다 아님`은 어느 쪽에도 세지 않는다\n"
        )

    def _render_pdf_only_fields(self) -> str:
        table = render_table(
            ("필드", "정답 있는 칸", "LLM이 맞힌 칸", "대상", "출처"), _PDF_ONLY_SCORES
        )
        return (
            "\n## HTML에 없는 필드\n\n"
            f"{len(PDF_FIELDS)}개 필드({', '.join(PDF_FIELDS)})는 HTML 쪽 값이 없다"
            f"(`truth.parse_truth`가 읽는 필드 {len(FIELDS)}개에 없다). "
            "그래서 위 판정할 칸에 들어갈 수 없고, PDF 쪽 숫자만 #152 리포트에서 옮긴다. "
            f"정답은 jw가 아니라 구현 루프가 PDF를 읽고 적었다.\n\n{table}"
        )
