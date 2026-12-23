"""거주지 묶음 고르기가 149건에서 무엇을 고르는지 재고, 두 코드의 값을 비교한다(#184).

청약홈·OpenAI를 부르지 않는다. `data/raw`의 PDF만 읽는다.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from cheongyak_extract.pdf_only.resident_block import (
    LinePosition,
    ResidentBlock,
    ResidentBlockFinder,
)
from cheongyak_extract.pdf_only.samples import list_readable_pbnos
from cheongyak_extract.pdf_text import read_pages
from cheongyak_extract.utils.files import write_text_file
from cheongyak_extract.utils.markdown import render_table
from cheongyak_extract.utils.text import collapse_whitespace

MAX_TEXT_LINES = 5  # 규칙 1 묶음의 글이 든 줄 상한(통과 기준 1)
REQUIRED_LINES = {  # 상한에 걸려도 묶음에 남아야 하는 줄(실패 징후 1)
    "2026000310": "①지역 : 해당지역 거주자(남양주시",
    "2026000293": "해당지역 거주자 (강릉시 6개월 이상",
}
RULE_NAMES = {1: "규칙 1", 2: "규칙 2", 3: "규칙 3", None: "전체"}


@dataclass(frozen=True)
class BlockSnapshot:
    """공고 하나에서 고른 묶음을 잰 값. 묶음이 없으면 rule과 page가 None이다.

    Attributes:
        rule: 묶음을 찾은 규칙(1·2·3).
        page: 묶음이 있는 쪽.
        chars: 묶음의 글자 수.
        lines: 글이 든 줄 수.
        text: 묶음 본문.
    """

    rule: int | None
    page: int | None
    chars: int
    lines: int
    text: str

    @classmethod
    def from_block(cls, block: ResidentBlock | None) -> "BlockSnapshot":
        """묶음을 재서 만든다.

        Args:
            block: 고른 묶음. 못 찾았으면 None.

        Returns:
            잰 값.
        """
        if block is None:
            return cls(rule=None, page=None, chars=0, lines=0, text="")
        text_line_count = sum(bool(line.strip()) for line in block.text.split("\n"))
        return cls(block.rule, block.page, len(block.text), text_line_count, block.text)

    def is_same_block(self, other: "BlockSnapshot") -> bool:
        """규칙·쪽·본문이 모두 같으면 True.

        Args:
            other: 맞춰 볼 다른 값.

        Returns:
            같은 묶음이면 True.
        """
        return (self.rule, self.page, self.text) == (other.rule, other.page, other.text)

    def describe(self) -> str:
        """`규칙 1 7쪽 · 210자 · 5줄`처럼 한 줄로 쓴다."""
        if self.rule is None:
            return RULE_NAMES[None]
        return f"{RULE_NAMES[self.rule]} {self.page}쪽 · {self.chars}자 · {self.lines}줄"


def write_snapshots(raw_dir: Path, json_path: Path) -> dict[str, BlockSnapshot]:
    """PDF에 텍스트가 있는 공고를 지금 코드로 재서 JSON으로 쓴다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).
        json_path: JSON을 쓸 경로.

    Returns:
        공고 번호 -> 잰 값.
    """
    snapshots = measure_blocks(_read_all_pages(raw_dir))
    data = {pbno: asdict(snapshot) for pbno, snapshot in snapshots.items()}
    write_text_file(json_path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return snapshots


def write_comparison_report(
    raw_dir: Path, before_path: Path, report_path: Path, command: str, base_commit: str
) -> str:
    """main에서 잰 값과 지금 코드의 값을 비교한 리포트를 쓴다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).
        before_path: main 코드로 쓴 JSON.
        report_path: 리포트를 쓸 경로.
        command: 리포트에 적을 재현 명령.
        base_commit: main 코드의 커밋.

    Returns:
        리포트 글.
    """
    data = json.loads(before_path.read_text(encoding="utf-8"))
    before = {pbno: BlockSnapshot(**snapshot) for pbno, snapshot in data.items()}
    comparison = BoundComparison(before, _read_all_pages(raw_dir))
    markdown = comparison.render(command, base_commit)
    report_path.write_text(markdown, encoding="utf-8")
    return markdown


def measure_blocks(pages_by_pbno: dict[str, list[str]]) -> dict[str, BlockSnapshot]:
    """공고마다 고른 묶음을 잰다. 공고 번호 순서로 놓는다.

    Args:
        pages_by_pbno: 공고 번호 -> 쪽별 텍스트.

    Returns:
        공고 번호 -> 잰 값.
    """
    return {
        pbno: BlockSnapshot.from_block(ResidentBlockFinder(pages).find())
        for pbno, pages in sorted(pages_by_pbno.items())
    }


def _read_all_pages(raw_dir: Path) -> dict[str, list[str]]:
    return {
        pbno: read_pages(raw_dir / pbno / "notice.pdf") for pbno in list_readable_pbnos(raw_dir)
    }


class BoundComparison:
    """main에서 잰 묶음과 지금 코드가 고른 묶음을 공고마다 비교한다."""

    def __init__(
        self, before: dict[str, BlockSnapshot], pages_by_pbno: dict[str, list[str]]
    ) -> None:
        """비교할 것을 받아 지금 코드의 값을 잰다.

        Args:
            before: main에서 잰 값.
            pages_by_pbno: 공고 번호 -> 쪽별 텍스트.
        """
        self._before = before
        self._pages_by_pbno = pages_by_pbno
        self._after = measure_blocks(pages_by_pbno)
        self._changed = [
            pbno
            for pbno, snapshot in self._after.items()
            if not before[pbno].is_same_block(snapshot)
        ]

    def render(self, command: str, base_commit: str) -> str:
        """통과 기준 6과 실패 징후 1·2를 볼 수 있는 리포트를 쓴다.

        Args:
            command: 리포트에 적을 재현 명령.
            base_commit: main 코드의 커밋.
        """
        lines = [
            "# 거주지 묶음 규칙 1 상한·규칙 3 일반공급 절 한정 — 149건 비교 (#184)",
            "",
            "재현:",
            "",
            "```",
            command,
            "```",
            "",
            f"비교 기준: main(`{base_commit}`)의 `reports/resident-bound-before.json`. "
            "청약홈·OpenAI 요청 없음.",
            "",
            *self._render_changes(),
            *self._render_rule_1_bound(),
            *self._render_rule_3_places(),
        ]
        # PDF에서 온 줄 끝 공백이 리포트에 남지 않게 한다
        return "\n".join(line.rstrip() for line in "\n".join(lines).split("\n"))

    def _render_changes(self) -> list[str]:
        """규칙별 공고 수와 바뀐 공고."""
        before_rules = [snapshot.rule for snapshot in self._before.values()]
        after_rules = [snapshot.rule for snapshot in self._after.values()]
        rule_rows = [
            (name, before_rules.count(rule), after_rules.count(rule))
            for rule, name in RULE_NAMES.items()
        ]
        changed_rows = [
            (pbno, self._before[pbno].describe(), self._after[pbno].describe())
            for pbno in self._changed
        ]
        return [
            f"공고 {len(self._after)}건 중 묶음(규칙·쪽·본문)이 바뀐 공고 {len(self._changed)}건.",
            "",
            render_table(("고른 규칙", "main 공고 수", "이 브랜치 공고 수"), rule_rows),
            "## 바뀐 공고",
            "",
            render_table(("공고", "main", "이 브랜치"), changed_rows),
        ]

    def _render_rule_1_bound(self) -> list[str]:
        """실패 징후 1: 상한을 넘는 묶음, 상한에 걸려 잘린 묶음과 그 전문."""
        over = [
            pbno
            for pbno, snapshot in self._after.items()
            if snapshot.rule == 1 and snapshot.lines > MAX_TEXT_LINES
        ]
        cut = [
            pbno
            for pbno in self._changed
            if self._before[pbno].rule == 1 and self._after[pbno].rule == 1
        ]
        lines = [
            "## 실패 징후 1 — 규칙 1 길이 상한",
            "",
            f"- 규칙 1 묶음 중 글이 든 줄이 {MAX_TEXT_LINES}개를 넘는 묶음: "
            f"{len(over)}건 {' '.join(over)}",
            f"- 상한에 걸려 잘린 공고: {len(cut)}건 {' '.join(cut)}",
        ]
        for pbno, required_line in REQUIRED_LINES.items():
            if pbno in self._after:
                # PDF 줄의 공백 수가 달라도 같은 줄로 본다
                block_text = collapse_whitespace(self._after[pbno].text)
                is_kept = collapse_whitespace(required_line) in block_text
                lines.append(
                    f"- {pbno} 묶음에 「{required_line}」 줄이 남았나(공백 수는 무시): "
                    f"{'예' if is_kept else '아니오'}"
                )
        lines.append("")
        for pbno in cut:
            before, after = self._before[pbno], self._after[pbno]
            title = f"잘린 묶음 전문 — {pbno} ({before.describe()} → {after.describe()})"
            lines += [title, "", "```", after.text, "```", ""]
        return lines

    def _render_rule_3_places(self) -> list[str]:
        """실패 징후 2: 규칙 3 문장이 일반공급 절 제목 줄 아래에 있나."""
        rows = [
            self._describe_sentence(pbno)
            for pbno in sorted(self._after)
            if 3 in (self._before[pbno].rule, self._after[pbno].rule)
        ]
        headers = (
            "공고",
            "main 규칙",
            "지금 규칙",
            "첫 일반공급 절 제목 줄",
            "고른 문장",
            "제목 줄 아래",
            "문장 첫 줄",
        )
        whole = [pbno for pbno, snapshot in self._after.items() if snapshot.rule is None]
        return [
            "## 실패 징후 2 — 규칙 3 문장의 위치",
            "",
            render_table(headers, rows),
            f"PDF 전체를 넘기는 공고: {len(whole)}/{len(self._after)} {' '.join(whole)}",
            "",
        ]

    def _describe_sentence(self, pbno: str) -> tuple[str, ...]:
        """규칙 3 표의 한 줄."""
        pages, after = self._pages_by_pbno[pbno], self._after[pbno]
        title = ResidentBlockFinder(pages).find_general_title()
        title_text = "없음"
        if title:
            title_line = pages[title.page - 1].split("\n")[title.line - 1].strip()
            title_text = f"{title.page}쪽 {title.line}줄 「{title_line}」"
        sentence_line = after.text.split("\n")[0].strip() if after.rule == 3 else None
        place = _find_line(pages, after.page, sentence_line, title) if sentence_line else None
        return (
            pbno,
            RULE_NAMES[self._before[pbno].rule],
            RULE_NAMES[after.rule],
            title_text,
            f"{place.page}쪽 {place.line}줄" if place else "—",
            "예" if place and title and place > title else "아니오",
            sentence_line or "—",
        )


def _find_line(
    pages: list[str], page_number: int, text: str, title: LinePosition | None
) -> LinePosition | None:
    """그 쪽에서 text와 같은 첫 줄의 위치. 제목 줄과 같은 쪽이면 제목 줄 아래만 본다."""
    for line_number, line in enumerate(pages[page_number - 1].split("\n"), start=1):
        position = LinePosition(page_number, line_number)
        if line.strip() == text and (title is None or position > title):
            return position
    return None
