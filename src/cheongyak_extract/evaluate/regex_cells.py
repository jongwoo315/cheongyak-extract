"""정규식으로 뽑은 값을 칸마다 정답과 맞춰 본다. LLM 비교와 PDF 대조가 같이 쓴다."""

from dataclasses import dataclass
from pathlib import Path

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.errors import UnusableNotice
from cheongyak_extract.evaluate.notice_analyzer import NoticeAnalyzer
from cheongyak_extract.models import SkippedNotice


@dataclass(frozen=True)
class RegexCell:
    """정답이 있는 칸 하나에서 정규식이 낸 결과.

    Attributes:
        pbno: 공고 번호.
        field: 필드 이름.
        state: 칸 상태. metrics의 RIGHT·BLANK·WRONG 중 하나.
        value: 정규식이 뽑은 값.
        truth: 청약홈 정답.
    """

    pbno: str
    field: str
    state: str
    value: str | None
    truth: str | None


@dataclass(frozen=True)
class RegexResult:
    """공고 여러 건에서 정규식이 낸 칸과 건너뛴 공고."""

    cells: list[RegexCell]
    skipped: list[SkippedNotice]


def judge_regex_cells(pbnos: list[str], raw_dir: Path) -> RegexResult:
    """받아 둔 공고를 정규식으로 뽑아 정답이 있는 칸만 모은다.

    Args:
        pbnos: 공고 번호.
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).

    Returns:
        칸마다 상태와 값, 건너뛴 공고.
    """
    analyzer = NoticeAnalyzer(ask=None)
    cells: list[RegexCell] = []
    skipped: list[SkippedNotice] = []
    for pbno in pbnos:
        try:
            doc = analyzer.analyze(raw_dir / pbno)
        except UnusableNotice as error:
            skipped.append(SkippedNotice(pbno, str(error)))
            continue
        for name in FIELDS:
            if state := doc.judge_cell(name):
                value, truth = doc.extracted[name].value, doc.truth[name]
                cells.append(RegexCell(pbno, name, state, value, truth))
    return RegexResult(cells, skipped)
