"""커밋된 리포트(reports/*.md)에서 숫자를 다시 읽는다. 손으로 옮기지 않으려고 둔다."""

import re
from dataclasses import dataclass

from cheongyak_extract.errors import ReportFormatError


@dataclass(frozen=True)
class StateCounts:
    """칸 상태별 수.

    Attributes:
        total: 정답이 있는 칸.
        right: 맞은 칸.
        blank: 비운 칸.
        wrong: 다른 값으로 채운 칸.
    """

    total: int
    right: int
    blank: int
    wrong: int


@dataclass(frozen=True)
class ExtractNewReport:
    """extract-new.md에서 읽은 LLM(C안) 결과.

    Attributes:
        counts: 상태별 칸 수.
        right_by_field: 필드 -> (정답 있는 칸, 맞은 칸).
        wrong_cells: 틀리게 채운 칸의 (공고, 필드). 이 밖의 칸은 맞다.
    """

    counts: StateCounts
    right_by_field: dict[str, tuple[int, int]]
    wrong_cells: set[tuple[str, str]]


def parse_extract_new_report(markdown: str) -> ExtractNewReport:
    """extract-new.md의 C안 합계 줄, 필드별 C안 맞음, 틀리게 채운 칸 표를 읽는다.

    Args:
        markdown: 리포트 파일의 글.

    Returns:
        합계와 필드별 칸 수, 틀리게 채운 칸.

    Raises:
        ReportFormatError: 표를 못 찾았거나, 칸 표의 행 수가 합계와 안 맞을 때.
    """
    total_row = _require_match(
        re.search(
            r"^\| C \| (\d+) \| (\d+) \(\d+%\) \| (\d+) \(\d+%\) \| (\d+) \(\d+%\) \|",
            markdown,
            re.M,
        ),
        "C안 합계 줄",
    )
    counts = StateCounts(*map(int, total_row.groups()))
    field_rows = re.finditer(
        r"^\| ([^|]+) \| (\d+) \| \d+ \(\d+%\) \| \d+ \(\d+%\) \| (\d+) \(\d+%\) \|$",
        markdown,
        re.M,
    )
    right_by_field = {row[1]: (int(row[2]), int(row[3])) for row in field_rows}
    if not right_by_field:
        raise ReportFormatError("리포트에서 필드별 맞은 칸 표를 못 찾았다")
    wrong_table = _require_match(
        re.search(r"틀리게 채운 칸:\n(.*?)\n토큰:", markdown, re.S), "틀리게 채운 칸 표"
    )[1]
    wrong_cells = {
        (row[1], row[2]) for row in re.finditer(r"^\| (\d{10}) \| ([^|]+) \|", wrong_table, re.M)
    }
    # 표에 없는 칸을 맞음으로 읽으므로 비움이 있거나 틀린 칸 수가 어긋나면 읽을 수 없다
    if counts.blank or len(wrong_cells) != counts.wrong:
        raise ReportFormatError(
            f"틀리게 채운 칸 표({len(wrong_cells)}칸)가 "
            f"C안 합계(비움 {counts.blank}, 틀림 {counts.wrong})와 안 맞는다"
        )
    return ExtractNewReport(counts, right_by_field, wrong_cells)


def parse_wrong_cell_values(markdown: str) -> dict[tuple[str, str], str | None]:
    """extract-new.md 「틀리게 채운 칸」 표의 추출값 열을 읽는다.

    Args:
        markdown: 리포트 파일의 글.

    Returns:
        (공고, 필드) -> LLM이 채운 값.

    Raises:
        ReportFormatError: 표가 없거나 열 수가 다를 때.
    """
    table = _require_match(
        re.search(r"틀리게 채운 칸:\n(.*?)\n토큰:", markdown, re.S), "틀리게 채운 칸 표"
    )[1]
    values: dict[tuple[str, str], str | None] = {}
    # splitlines()는 \r·\x0c 같은 글자에서도 잘라 추출값이 끊긴다
    for line in table.split("\n"):
        if not re.match(r"\| \d{10} \| ", line):
            continue
        columns = re.split(r"(?<!\\) \| ", line.removeprefix("| ").removesuffix(" |"))
        if len(columns) != 6:
            raise ReportFormatError(
                f"틀리게 채운 칸 표의 열이 {len(columns)}개다. 6개여야 한다: {line[:60]}"
            )
        pbno, field, _, cell = columns[:4]
        value = cell.replace("\\|", "|").replace(" ⏎ ", "\n")
        values[(pbno, field)] = None if value == "—" else value
    return values


def parse_extract_tune_report(markdown: str) -> StateCounts:
    """extract-tune.md `## 수정마다 한 줄` 표의 마지막 C안 줄을 읽는다.

    Args:
        markdown: 리포트 파일의 글.

    Returns:
        마지막 C안의 칸 수.

    Raises:
        ReportFormatError: 표나 C안 줄을 못 찾았을 때.
    """
    section = _require_match(
        re.search(r"## 수정마다 한 줄\n(.*?)(?:\n## |\Z)", markdown, re.S), "수정마다 한 줄 표"
    )[1]
    return _read_last_edit_row(section, r"\| C ", "C안 줄을")


def parse_regex_tune_report(markdown: str) -> StateCounts:
    """regex-tune.md 수정 표의 마지막 줄을 읽는다.

    Args:
        markdown: 리포트 파일의 글.

    Returns:
        마지막 수정의 칸 수.

    Raises:
        ReportFormatError: 수정 표를 못 찾았을 때.
    """
    return _read_last_edit_row(markdown, "", "수정 표를")


def parse_regex_summary(markdown: str) -> StateCounts:
    """eval 리포트의 `정답 있는 칸 N · 맞음 N · 비움 N · 틀리게 채움 N` 줄을 읽는다.

    Args:
        markdown: 리포트 파일의 글.

    Returns:
        그 줄에 적힌 칸 수.

    Raises:
        ReportFormatError: 그 줄이 없을 때.
    """
    matched = _require_match(
        re.search(r"정답 있는 칸 (\d+) · 맞음 (\d+) · 비움 (\d+) · 틀리게 채움 (\d+)", markdown),
        "합계 줄",
    )
    return StateCounts(*map(int, matched.groups()))


def parse_pbnos(markdown: str) -> list[str]:
    """eval 리포트에서 처리한 공고와 건너뛴 공고의 번호를 모두 읽는다.

    Args:
        markdown: 리포트 파일의 글.

    Returns:
        공고 번호.

    Raises:
        ReportFormatError: 맨 위 공고 목록이 없을 때.
    """
    listed = _require_match(re.search(r"^공고 \d+건: (.+)$", markdown, re.M), "공고 목록")[1]
    skipped = re.findall(r"^- (\d{10}): ", markdown, re.M)
    # 방식이 둘이면 같은 공고가 겹친다
    return list(dict.fromkeys([*listed.split(", "), *skipped]))


def _read_last_edit_row(markdown: str, rule_column: str, missing: str) -> StateCounts:
    """`| 수정 | 바꾼 것 | (안 |) 맞음 | 비움 | 다른 값으로 채움 |` 표의 마지막 줄을 읽는다."""
    share = r"(\d+) \([\d.]+%\)"
    rows = re.findall(
        rf"^\| \d+ \|[^|]*{rule_column}\| {share} \| {share} \| {share} \|$", markdown, re.M
    )
    if not rows:
        raise ReportFormatError(f"리포트에서 {missing} 못 찾았다")
    right, blank, wrong = map(int, rows[-1])
    return StateCounts(right + blank + wrong, right, blank, wrong)


def _require_match(matched: re.Match[str] | None, what: str) -> re.Match[str]:
    if matched is None:
        raise ReportFormatError(f"리포트에서 {what}을(를) 못 찾았다. 리포트 형식이 바뀌었는지 본다")
    return matched
