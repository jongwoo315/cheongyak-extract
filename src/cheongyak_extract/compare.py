"""정규식과 LLM을 같은 칸에서 나란히 놓은 reports/regex-vs-llm.md를 만든다.

실행: python -m cheongyak_extract.compare

LLM 숫자는 커밋된 리포트(extract-new.md, extract-tune.md)를 읽어 온다. 손으로 옮기지 않고
OpenAI도 부르지 않는다. 정규식 숫자는 같은 규칙으로 다시 세고 reports/regex-*.md의 합계와 맞춰 본다.
"""

from cheongyak_extract.constants import RAW_DIR, REPORT_DIR
from cheongyak_extract.evaluate.regex_cells import RegexCell, judge_regex_cells
from cheongyak_extract.evaluate.reports.committed_reports import (
    StateCounts,
    parse_extract_new_report,
    parse_extract_tune_report,
    parse_pbnos,
    parse_regex_summary,
    parse_regex_tune_report,
)
from cheongyak_extract.evaluate.reports.regex_vs_llm import RegexVsLlmReport, count_states
from cheongyak_extract.utils.files import write_text_file


def build_report() -> RegexVsLlmReport:
    """커밋된 리포트를 읽고 정규식 칸을 다시 세어 리포트를 만든다.

    Raises:
        SystemExit: 다시 센 값이 커밋된 리포트의 합계와 다를 때.
    """
    extract_new_markdown = _read_report("extract-new.md")
    regex_more_markdown = _read_report("regex-more.md")
    llm_new = parse_extract_new_report(extract_new_markdown)
    llm_tune = parse_extract_tune_report(_read_report("extract-tune.md"))
    new_cells = judge_regex_cells(parse_pbnos(extract_new_markdown), RAW_DIR).cells
    tune_pbnos = parse_pbnos(_read_report("extract-tune-0.md"))
    tune_cells = judge_regex_cells(tune_pbnos, RAW_DIR).cells
    remaining = judge_regex_cells(parse_pbnos(regex_more_markdown), RAW_DIR)

    require_same_total("재는 20건", llm_new.counts.total, new_cells)
    require_same_total("다듬는 29건", llm_tune.total, tune_cells)
    _require_same_counts("재는 20건", new_cells, parse_regex_summary(_read_report("regex-new.md")))
    regex_tune_counts = parse_regex_tune_report(_read_report("regex-tune.md"))
    _require_same_counts("다듬는 29건", tune_cells, regex_tune_counts)
    _require_same_counts("남은 건", remaining.cells, parse_regex_summary(regex_more_markdown))
    return RegexVsLlmReport(new_cells, llm_new, tune_cells, llm_tune, remaining)


def require_same_total(label: str, llm_total: int, cells: list[RegexCell]) -> None:
    """LLM과 정규식이 같은 칸 수를 쟀는지 본다. 다르면 서로 다른 공고를 비교하게 된다.

    Args:
        label: 오류 문구에 쓸 공고 묶음 이름.
        llm_total: LLM 리포트의 칸 수.
        cells: 정규식으로 뽑은 칸.

    Raises:
        SystemExit: 칸 수가 다를 때.
    """
    if llm_total != len(cells):
        raise SystemExit(f"{label}: LLM 칸 {llm_total}개와 정규식 칸 {len(cells)}개가 다르다")


def _require_same_counts(label: str, cells: list[RegexCell], committed: StateCounts) -> None:
    """다시 센 정규식 칸 수가 커밋된 리포트의 합계와 같은지 본다."""
    counts = count_states(cells)
    if counts != committed:
        raise SystemExit(f"{label}: 다시 센 값 {counts}이 리포트 합계 {committed}와 다르다")


def _read_report(name: str) -> str:
    return (REPORT_DIR / name).read_text(encoding="utf-8")


def main() -> int:
    """리포트를 파일로 쓰고 화면에도 찍는다."""
    markdown = build_report().render()
    write_text_file(REPORT_DIR / "regex-vs-llm.md", markdown)
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
