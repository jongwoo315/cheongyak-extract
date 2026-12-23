"""필드별 eval 리포트. 지표 정의는 docs/plans/146-1025-design-skeleton.md §리포트 지표."""

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.evaluate.metrics import (
    WRONG,
    CellCounts,
    Doc,
    FieldMetrics,
    count_cells,
    measure_field,
)
from cheongyak_extract.extract.field_extractor import (
    BAD_CELL,
    BAD_JSON,
    DEFAULT_RULE,
    NO_KEY,
    RULES,
)
from cheongyak_extract.utils.markdown import format_count_share, render_table

COMPANY_FIELDS = ("시행사", "시공사")
# 응답 모양이 깨져 비운 칸. LLM이 일부러 비운 것도, 근거 규칙으로 비운 것도 아니다
_SHAPE_ERRORS = (BAD_JSON, BAD_CELL, NO_KEY)


class EvalReport:
    """공고들의 추출 결과를 markdown 표로 쓴다."""

    def __init__(self, docs: list[Doc], fields: tuple[str, ...] = FIELDS) -> None:
        """리포트에 쓸 것을 받아 둔다.

        Args:
            docs: 공고별 정답과 추출 결과.
            fields: 셀 필드.
        """
        self._docs = docs
        self._fields = fields

    def measure_fields(self) -> list[FieldMetrics]:
        """필드마다 지표를 센다."""
        return [measure_field(self._docs, name) for name in self._fields]

    def render(self) -> str:
        """LLM으로 뽑은 결과를 쓴다. 본 표, A·B·C안 비교, 틀린 칸, 토큰 순서다."""
        parts = [f"{self.render_metrics_table()}\n"]
        if DEFAULT_RULE == "C":
            parts.append(
                "표의 「지어낸 값」·「근거 위치 맞음」은 근거 문장이 PDF에 없어도 값이 그 쪽에 "
                "있어 남긴 칸(C안)까지 센다. 값이 틀렸다는 뜻이 아니다.\n\n"
            )
        parts.append(self.render_summary())
        if rule_table := self.render_rule_table():
            parts.append(f"\n값을 남기는 조건 A·B·C안 (같은 LLM 응답에 건 결과):\n\n{rule_table}")
            parts.append(f"\n필드별 맞은 칸:\n\n{self.render_rule_table_by_field()}")
        parts.append(f"\n틀리게 채운 칸:\n\n{self.render_wrong_cells()}")
        parts.append(self.render_shape_errors())
        parts.append(f"\n토큰:\n\n{self.render_token_table()}")
        return "".join(parts)

    def render_regex_section(self) -> str:
        """정규식으로 뽑은 결과를 쓴다. A·B·C안, LLM이 값을 준 칸, 토큰이 없다."""
        return (
            f"{self.render_metrics_table()}\n{self.render_state_counts()}"
            f"\n틀리게 채운 칸:\n\n{self.render_wrong_cells()}"
        )

    def render_metrics_table(self) -> str:
        """필드마다 한 줄인 본 표."""
        headers = (
            "필드",
            "정답 있음",
            "정확도",
            "빈 칸",
            "지어낸 값",
            "비어야 하는데 채움",
            "근거 위치 맞음",
            "틀리게 채움",
            "근거 확인 못해 비움",
        )
        rows = [
            (
                metrics.field,
                metrics.with_truth,
                _format_rate(metrics.accuracy),
                _format_rate(metrics.blank_rate),
                metrics.fabricated,
                metrics.filled_empty,
                _format_rate(metrics.evidence_page_rate),
                metrics.wrong,
                metrics.ungrounded,
            )
            for metrics in self.measure_fields()
        ]
        return render_table(headers, rows)

    def render_summary(self) -> str:
        """상태별 칸 수와, LLM이 값을 준 칸 중 근거를 확인 못해 비운 비율."""
        counts = count_cells(self._docs, self._fields)
        if not counts.given:
            return f"{self.render_state_counts()}\nLLM이 값을 준 칸 없음\n"
        return (
            f"{self.render_state_counts()}\n"
            f"LLM이 값을 준 {counts.given}칸 중 근거를 확인 못해 비운 칸 {counts.rule_blanked}"
            f" ({_format_rate(counts.rule_blanked / counts.given)})\n"
        )

    def render_state_counts(self) -> str:
        """상태별 칸 수 한 줄."""
        counts = count_cells(self._docs, self._fields)
        return (
            f"정답 있는 칸 {counts.total} · 맞음 {counts.right} · "
            f"비움 {counts.blank} · 틀리게 채움 {counts.wrong}\n"
        )

    def render_rule_table(self) -> str:
        """A·B·C안을 같은 응답에 걸었을 때의 칸 수. 안 결과가 없으면 빈 문자열."""
        if not _pick_docs_with_rules(self._docs):
            return ""
        headers = (
            "안",
            "정답 있는 칸",
            "맞음",
            "비움",
            "틀리게 채움",
            "LLM이 값을 준 칸",
            "그 조건으로 비운 칸",
        )
        rows = []
        for rule in RULES:
            counts = _count_cells_with_rule(self._docs, rule, self._fields)
            blanked_share = format_count_share(counts.rule_blanked, counts.given, decimals=0)
            rows.append((rule, *_format_state_shares(counts), counts.given, blanked_share))
        return render_table(headers, rows)

    def render_rule_table_by_field(self) -> str:
        """필드별로 안마다 맞은 칸 수와 비율(정답 있는 칸 기준). 안 결과가 없으면 빈 문자열."""
        if not _pick_docs_with_rules(self._docs):
            return ""
        rows = []
        for name in self._fields:
            counts_by_rule = [_count_cells_with_rule(self._docs, rule, (name,)) for rule in RULES]
            shares = [
                format_count_share(counts.right, counts.total, decimals=0)
                for counts in counts_by_rule
            ]
            rows.append((name, counts_by_rule[0].total, *shares))
        return render_table(("필드", "정답 있는 칸", *(f"{rule}안 맞음" for rule in RULES)), rows)

    def render_wrong_cells(self) -> str:
        """틀리게 채운 칸을 한 줄씩. 원인(LLM 오답·정규화·정답 쪽)은 사람이 PDF를 보고 적는다."""
        rows = []
        for doc in self._docs:
            for name in self._fields:
                if doc.judge_cell(name) == WRONG:
                    cell = doc.extracted[name]
                    rows.append(
                        (doc.pbno, name, doc.truth[name], cell.value, cell.evidence, cell.page)
                    )
        if not rows:
            return "틀리게 채운 칸 없음\n"
        return render_table(("공고", "필드", "정답", "추출값", "근거", "쪽"), rows)

    def render_shape_errors(self) -> str:
        """응답 모양이 깨져 비운 칸. LLM이 비운 칸과 섞여 보이지 않게 한다. 없으면 빈 문자열."""
        rows = []
        for doc in self._docs:
            for name, reason in doc.blank_reasons.items():
                if reason in _SHAPE_ERRORS:
                    rows.append((doc.pbno, name, reason))
        if not rows:
            return ""
        return f"\n응답 모양이 깨져 비운 칸:\n\n{render_table(('공고', '필드', '이유'), rows)}"

    def render_token_table(self) -> str:
        """공고마다 토큰 수와 합계. 토큰을 모르는 공고는 `—`로 쓴다."""
        rows = [
            (doc.pbno, f"{doc.usage.input_tokens:,}", f"{doc.usage.output_tokens:,}")
            if doc.usage
            else (doc.pbno, None, None)
            for doc in self._docs
        ]
        output_tokens = sum(doc.usage.output_tokens for doc in self._docs if doc.usage)
        rows.append(("합계", f"{_sum_input_tokens(self._docs):,}", f"{output_tokens:,}"))
        return render_table(("공고", "입력 토큰", "출력 토큰"), rows)


class TextModeReport:
    """PDF 텍스트 방식(T0·T1)마다 나온 결과를 나란히 쓴다."""

    def __init__(
        self, docs_by_mode: dict[str, list[Doc]], fields: tuple[str, ...] = FIELDS
    ) -> None:
        """비교할 것을 받아 둔다.

        Args:
            docs_by_mode: 텍스트 방식 -> 그 방식으로 뽑은 결과.
            fields: 셀 필드.
        """
        self._docs_by_mode = docs_by_mode
        self._fields = fields

    def render(self) -> str:
        """방식별 표와 입력 토큰 비를 쓴다."""
        return f"텍스트 방식별 결과:\n\n{self.render_mode_table()}{self.render_token_ratio()}"

    def render_mode_table(self) -> str:
        """방식마다 A·B·C안 칸 수, 회사 필드의 틀리게 채운 칸, 입력 토큰 합계."""
        headers = (
            "방식",
            "안",
            "정답 있는 칸",
            "맞음",
            "비움",
            "틀리게 채움",
            "시행사·시공사 틀리게 채움",
            "입력 토큰 합계",
            "처리한 공고",
        )
        company_fields = tuple(name for name in COMPANY_FIELDS if name in self._fields)
        rows = []
        for mode, docs in self._docs_by_mode.items():
            for rule in RULES:
                counts = _count_cells_with_rule(docs, rule, self._fields)
                company_wrong = _count_cells_with_rule(docs, rule, company_fields).wrong
                input_tokens = f"{_sum_input_tokens(docs):,}"
                rows.append(
                    (
                        mode,
                        rule,
                        *_format_state_shares(counts),
                        company_wrong,
                        input_tokens,
                        len(docs),
                    )
                )
        return render_table(headers, rows)

    def render_token_ratio(self) -> str:
        """T1 입력 토큰 ÷ T0 입력 토큰. 비교할 수 없으면 빈 문자열.

        한 방식이 큰 공고를 건너뛰면 합계가 어긋나므로 두 방식이 모두 처리한 공고끼리만 비교한다.
        """
        t0_docs, t1_docs = self._docs_by_mode.get("T0", []), self._docs_by_mode.get("T1", [])
        common = {doc.pbno for doc in t0_docs} & {doc.pbno for doc in t1_docs}
        t0_tokens = _sum_input_tokens([doc for doc in t0_docs if doc.pbno in common])
        t1_tokens = _sum_input_tokens([doc for doc in t1_docs if doc.pbno in common])
        if not t0_tokens:
            return ""
        return (
            f"입력 토큰 T1 ÷ T0 = {t1_tokens / t0_tokens:.2f}배 "
            f"(두 방식이 모두 처리한 공고 {len(common)}건)\n"
        )


def _count_cells_with_rule(docs: list[Doc], rule: str, fields: tuple[str, ...]) -> CellCounts:
    """rule안을 걸었을 때의 칸 수. 안 결과가 없는 공고는 뺀다."""
    return count_cells([doc.with_rule(rule) for doc in _pick_docs_with_rules(docs)], fields)


def _pick_docs_with_rules(docs: list[Doc]) -> list[Doc]:
    """A·B·C안 결과가 있는 것만 고른다."""
    return [doc for doc in docs if doc.results_by_rule]


def _format_state_shares(counts: CellCounts) -> tuple[object, ...]:
    """표에 이어 쓰는 네 칸: 정답 있는 칸, 맞음, 비움, 틀리게 채움."""
    shares = [
        format_count_share(count, counts.total, decimals=0)
        for count in (counts.right, counts.blank, counts.wrong)
    ]
    return (counts.total, *shares)


def _sum_input_tokens(docs: list[Doc]) -> int:
    return sum(doc.usage.input_tokens for doc in docs if doc.usage)


def _format_rate(rate: float | None) -> str:
    return "—" if rate is None else f"{rate:.0%}"
