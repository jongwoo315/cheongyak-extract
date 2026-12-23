"""정규식과 LLM을 같은 칸에서 나란히 놓은 reports/regex-vs-llm.md의 글."""

from collections.abc import Sequence
from dataclasses import dataclass

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.evaluate.metrics import BLANK, RIGHT, WRONG
from cheongyak_extract.evaluate.regex_cells import RegexCell, RegexResult
from cheongyak_extract.evaluate.reports.committed_reports import ExtractNewReport, StateCounts
from cheongyak_extract.utils.markdown import format_count_share, render_table

_ONLY_REGEX_RIGHT = "정규식 맞음, LLM 틀림"
_ONLY_LLM_RIGHT = "정규식 틀림, LLM 맞음"
_BOTH_WRONG = "둘 다 틀림"
_BOTH_RIGHT = "둘 다 맞음"
_STATE_NAMES = {RIGHT: "맞음", BLANK: "비움", WRONG: "다른 값으로 채움"}
_COUNT_HEADERS = ("추출", "정답 있는 칸", "맞음", "비움", "다른 값으로 채움")

_INTRODUCTION = (
    "LLM 숫자는 커밋된 리포트 `reports/extract-new.md`·`reports/extract-tune.md`에서 읽었다. "
    "LLM을 다시 부르지 않았고 OpenAI API를 쓰지 않았다. 정규식 숫자는 규칙을 고정한 뒤 "
    "`reports/regex-new.md`·`regex-tune.md`·`regex-more.md`와 같은 규칙으로 센 값이다. "
    "칸은 공고 하나 × 필드 하나이고 청약홈 정답이 있는 칸만 센다.\n\n"
    "두 열은 정규화 기준이 다르다. 정규식은 지금 정규화로 셌고, LLM은 그 리포트를 만들 때의 "
    "정규화로 센 값을 그대로 읽었다. #183에서 주소 정규화가 쉼표·괄호를 공백으로 바꾸게 "
    "됐으므로 공급위치는 LLM 열만 이전 기준이다. 지금 정규화로 다시 세면 LLM이 틀렸다고 센 "
    "공급위치 2칸(2026000443·2026000437)이 맞음이 된다.\n\n"
)


@dataclass(frozen=True)
class RegexVsLlmReport:
    """정규식과 LLM 비교 리포트.

    Attributes:
        new_cells: 재는 공고 20건을 정규식으로 뽑은 칸.
        llm_new: 재는 공고 20건의 LLM 결과.
        tune_cells: 다듬는 공고 29건을 정규식으로 뽑은 칸.
        llm_tune: 다듬는 공고 29건의 LLM 칸 수.
        remaining: 남은 공고를 정규식으로 뽑은 결과. LLM 결과는 없다.
        fields: 셀 필드.
    """

    new_cells: list[RegexCell]
    llm_new: ExtractNewReport
    tune_cells: list[RegexCell]
    llm_tune: StateCounts
    remaining: RegexResult
    fields: tuple[str, ...] = FIELDS

    def render(self) -> str:
        """리포트 전체를 쓴다."""
        return (
            "# 정규식 baseline과 LLM 비교\n\n"
            f"{_INTRODUCTION}"
            f"## 1. 재는 공고 20건\n\n{self._render_new_counts()}\n"
            f"## 2. 필드별 맞은 칸 (재는 공고 20건)\n\n{self._render_new_fields()}"
            f"\n## 3. 다듬는 공고 29건\n\n{self._render_tune_counts()}\n"
            f"## 4. 칸마다 갈린 곳 (재는 공고 20건)\n\n{self._render_split_cells()}"
            "\n## 5. 규칙을 다듬은 공고와 안 본 공고의 차이 (맞은 칸 비율)\n\n"
            f"{self._render_rate_gaps()}"
            f"{self._render_remaining()}"
        )

    def _render_new_counts(self) -> str:
        return _render_count_table(
            [
                ("정규식", count_states(self.new_cells)),
                ("LLM(T0, C안)", self.llm_new.counts),
            ]
        )

    def _render_new_fields(self) -> str:
        rows = []
        for name in self.fields:
            total, right = _count_right_cells(self.new_cells, name)
            llm_total, llm_right = self.llm_new.right_by_field[name]
            regex_share = format_count_share(right, total, decimals=0)
            llm_share = format_count_share(llm_right, llm_total, decimals=0)
            rows.append((name, total, regex_share, llm_share))
        return render_table(("필드", "정답 있는 칸", "정규식 맞음", "LLM 맞음"), rows)

    def _render_tune_counts(self) -> str:
        table = _render_count_table(
            [("정규식", count_states(self.tune_cells)), ("LLM(T0, C안)", self.llm_tune)]
        )
        return (
            "정규식은 규칙을 고정한 뒤(수정 3) 값이다. "
            f"LLM은 `reports/extract-tune.md` 마지막 C안 줄이다.\n\n{table}"
        )

    def _render_split_cells(self) -> str:
        """한쪽이라도 틀린 칸을 구분마다 표로 쓴다."""
        groups = split_cells_by_winner(self.new_cells, self.llm_new.wrong_cells)
        group_sizes = [(name, len(cells)) for name, cells in groups.items()]
        parts = [
            "LLM 칸 상태는 `extract-new.md`의 「틀리게 채운 칸」 표에 있는 칸은 "
            "다른 값으로 채운 칸이고, "
            "나머지 칸은 맞다. 표의 `틀림`은 비웠거나 다른 값으로 채운 칸이다.\n\n",
            render_table(("구분", "칸 수"), group_sizes),
        ]
        headers = ("공고", "필드", "정규식", "정규식 추출값", "정답")
        for name in (_ONLY_REGEX_RIGHT, _ONLY_LLM_RIGHT, _BOTH_WRONG):
            rows = [
                (
                    cell.pbno,
                    cell.field,
                    _STATE_NAMES[cell.state],
                    _flatten_lines(cell.value),
                    _flatten_lines(cell.truth),
                )
                for cell in groups[name]
            ]
            table = render_table(headers, rows) if rows else "없음\n"
            parts.append(f"\n{name} ({len(rows)}칸):\n\n{table}")
        return "".join(parts)

    def _render_rate_gaps(self) -> str:
        new = ("재는 20건", count_states(self.new_cells))
        remaining_name = f"정규식 남은 {self._count_remaining_notices()}건"
        rows = [
            _format_rate_gap(("정규식 다듬는 29건", count_states(self.tune_cells)), new),
            _format_rate_gap((remaining_name, count_states(self.remaining.cells)), new),
            _format_rate_gap(
                ("LLM 다듬는 29건", self.llm_tune), ("재는 20건", self.llm_new.counts)
            ),
        ]
        return render_table(("비교", "값"), rows)

    def _render_remaining(self) -> str:
        done, skipped = self._count_remaining_notices(), self.remaining.skipped
        field_rows = []
        for name in self.fields:
            total, right = _count_right_cells(self.remaining.cells, name)
            field_rows.append((name, total, format_count_share(right, total, decimals=0)))
        parts = [
            f"\n## 6. 남은 공고 {done + len(skipped)}건 중 {done}건 (정규식만, LLM 없음)\n\n",
            "남은 공고에는 LLM 결과가 없어 비교하지 않는다. ",
            "규칙이 다듬는 공고에만 맞춰졌는지 보는 참고 숫자다.\n\n",
            _render_count_table([("정규식", count_states(self.remaining.cells))]),
            "\n",
            render_table(("필드", "정답 있는 칸", "정규식 맞음"), field_rows),
        ]
        if skipped:
            parts.append("\n건너뛴 공고:\n\n")
            parts += [f"- {notice.pbno}: {notice.reason}\n" for notice in skipped]
        return "".join(parts)

    def _count_remaining_notices(self) -> int:
        return len({cell.pbno for cell in self.remaining.cells})


def count_states(cells: list[RegexCell]) -> StateCounts:
    """칸 상태별 수.

    Args:
        cells: 셀 칸.

    Returns:
        맞음·비움·다른 값 칸 수.
    """
    states = [cell.state for cell in cells]
    return StateCounts(len(cells), states.count(RIGHT), states.count(BLANK), states.count(WRONG))


def split_cells_by_winner(
    cells: list[RegexCell], llm_wrong_cells: set[tuple[str, str]]
) -> dict[str, list[RegexCell]]:
    """같은 칸에서 정규식과 LLM 중 어느 쪽이 맞았는지로 나눈다.

    Args:
        cells: 정규식으로 뽑은 칸.
        llm_wrong_cells: LLM이 틀린 칸의 (공고, 필드). 이 밖의 칸은 LLM이 맞았다.

    Returns:
        구분 이름 -> 칸들. 구분 네 개가 언제나 다 들어 있다.
    """
    groups: dict[str, list[RegexCell]] = {
        name: [] for name in (_ONLY_REGEX_RIGHT, _ONLY_LLM_RIGHT, _BOTH_WRONG, _BOTH_RIGHT)
    }
    for cell in cells:
        is_regex_right = cell.state == RIGHT
        is_llm_right = (cell.pbno, cell.field) not in llm_wrong_cells
        if is_regex_right:
            group = _BOTH_RIGHT if is_llm_right else _ONLY_REGEX_RIGHT
        else:
            group = _ONLY_LLM_RIGHT if is_llm_right else _BOTH_WRONG
        groups[group].append(cell)
    return groups


def _render_count_table(labelled_counts: Sequence[tuple[str, StateCounts]]) -> str:
    rows = [
        (
            label,
            counts.total,
            format_count_share(counts.right, counts.total),
            format_count_share(counts.blank, counts.total),
            format_count_share(counts.wrong, counts.total),
        )
        for label, counts in labelled_counts
    ]
    return render_table(_COUNT_HEADERS, rows)


def _count_right_cells(cells: list[RegexCell], name: str) -> tuple[int, int]:
    """필드 하나의 (정답 있는 칸, 맞은 칸)."""
    states = [cell.state for cell in cells if cell.field == name]
    return len(states), states.count(RIGHT)


def _format_rate_gap(
    left: tuple[str, StateCounts], right: tuple[str, StateCounts]
) -> tuple[str, str]:
    """(이름, 칸 수) 둘의 맞은 비율과 그 차이."""
    (left_name, left_counts), (right_name, right_counts) = left, right
    left_rate, right_rate = _calculate_right_rate(left_counts), _calculate_right_rate(right_counts)
    gap = (left_rate - right_rate) * 100
    return f"{left_name} {left_rate:.2%} − {right_name} {right_rate:.2%}", f"{gap:+.2f}%p"


def _calculate_right_rate(counts: StateCounts) -> float:
    return counts.right / counts.total if counts.total else 0.0


def _flatten_lines(value: str | None) -> str | None:
    """이 리포트는 줄바꿈을 `⏎`가 아니라 공백으로 쓴다. 빈 문자열은 None과 같이 `—`가 된다."""
    return value.replace("\n", " ") if value else None
