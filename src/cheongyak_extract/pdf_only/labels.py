"""수동 정답 파일 둘(labels/pdf-only-50.json, labels/pdf-resident-30.json)을 읽고 검사한다."""

import json
from dataclasses import dataclass
from pathlib import Path

from cheongyak_extract.constants import PDF_FIELDS, RESIDENT
from cheongyak_extract.errors import LabelFileError
from cheongyak_extract.extract.grounding import is_grounded
from cheongyak_extract.pdf_only.resident_block import ResidentBlock, ResidentBlockFinder
from cheongyak_extract.pdf_only.samples import (
    NOTICE_COUNT,
    RESIDENT_NOTICE_COUNT,
    NoticeSplit,
    list_readable_pbnos,
    pick_notices,
    pick_resident_notices,
)
from cheongyak_extract.pdf_only.values import (
    find_unquoted_numbers,
    has_resident_form,
    is_percent_sum_off,
    normalize_pdf_value,
)
from cheongyak_extract.pdf_text import read_pages
from cheongyak_extract.quoted_value import QuotedValue, parse_quoted_value
from cheongyak_extract.utils.text import is_blank

# 정답 검사에 걸린 이유
QUOTE_NOT_ON_PAGE = "quote가 그 쪽 텍스트에 없음"
NUMBER_NOT_IN_QUOTE = "숫자가 quote에 없음"
NO_NORMAL_FORM = "값의 정규형을 만들 수 없음"
QUOTE_OUTSIDE_BLOCK = "코드가 고른 묶음 밖"
BAD_SHAPE = "값의 꼴이 표와 다름"
SUM_NOT_100 = "%의 합이 100이 아님"
NO_RULE_NOTE = "묶음이 없는 공고인데 note에 규칙 2·3 표시가 없음"
# 묶음이 없을 때 note에 적는 말. 규칙 2·3 중 어느 것으로 읽었는지 나타낸다
_RULE_NOTES = ("공통 표", "해당지역 우선 문장")


@dataclass(frozen=True)
class LabelSet:
    """정답 파일 하나의 구성.

    Attributes:
        name: 명령 옵션 `--set`에 쓰는 이름.
        fields: 정답이 적힌 필드.
        cell_count: 있어야 할 칸 수. 빈 파일이 「0/0」으로 깨끗해 보이지 않게 센다.
    """

    name: str
    fields: tuple[str, ...]
    cell_count: int

    def pick_split(self, readable_pbnos: list[str]) -> NoticeSplit:
        """이 파일에 들어 있어야 할 공고를 다시 뽑는다.

        Args:
            readable_pbnos: PDF에 텍스트가 있는 공고 번호.

        Returns:
            다시 뽑은 공고.
        """
        first_split = pick_notices(readable_pbnos)
        if self == TUNE_SET:
            return first_split
        return pick_resident_notices(readable_pbnos, first_split.pbnos)


TUNE_SET = LabelSet("tune", PDF_FIELDS, NOTICE_COUNT * len(PDF_FIELDS))  # 기존 50건 세 필드
TEST_SET = LabelSet("test", (RESIDENT,), RESIDENT_NOTICE_COUNT)  # 새 30건 거주지


@dataclass(frozen=True)
class LabelCell:
    """정답 칸 하나와 검사 결과.

    Attributes:
        pbno: 공고 번호.
        field: 필드 이름.
        value: 정답. 공고문에 없으면 None.
        quote: 근거 문장.
        page: 근거가 있는 쪽 번호.
        note: 메모. 값이 None이면 찾아본 쪽이 적혀 있다.
        problems: 정답 검사에 걸린 이유. 값이 없는 칸은 검사하지 않는다.
        rule: 거주지 값이 있는 칸에서 코드가 고른 묶음의 규칙(1·2·3). 묶음이 없으면 None.
        block_page: 그 묶음이 있는 쪽. 묶음이 없으면 None.
    """

    pbno: str
    field: str
    value: str | None
    quote: str | None
    page: int | None
    note: str | None
    problems: tuple[str, ...]
    rule: int | None = None
    block_page: int | None = None


@dataclass(frozen=True)
class LabelFile:
    """검사를 마친 정답 파일.

    Attributes:
        path: 파일 경로.
        split: 파일에 든 공고.
        pages_by_pbno: 공고 번호 -> 쪽별 텍스트.
        cells: 정답 칸.
    """

    path: Path
    split: NoticeSplit
    pages_by_pbno: dict[str, list[str]]
    cells: list[LabelCell]


def load_label_file(
    raw_dir: Path,
    path: Path,
    label_set: LabelSet,
    split: NoticeSplit | None = None,
    cell_count: int | None = None,
    readable_pbnos: list[str] | None = None,
) -> LabelFile:
    """정답 파일과 그 공고들의 PDF 텍스트를 읽고 검사한다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).
        path: 정답 파일 경로.
        label_set: 정답 파일의 구성.
        split: 파일에 들어 있어야 할 공고. 안 주면 코드가 다시 뽑는다.
        cell_count: 있어야 할 칸 수. 안 주면 label_set의 값을 쓴다.
        readable_pbnos: 뽑을 수 있는 공고. 안 주면 raw_dir에서 찾는다.

    Returns:
        정답 칸과 쪽별 텍스트.

    Raises:
        LabelFileError: 파일 구조가 틀렸을 때.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    if split is None:
        if readable_pbnos is None:
            readable_pbnos = list_readable_pbnos(raw_dir)
        split = label_set.pick_split(readable_pbnos)
    pages_by_pbno = {pbno: read_pages(raw_dir / pbno / "notice.pdf") for pbno in split.pbnos}
    checker = LabelChecker(
        split, pages_by_pbno, label_set.fields, cell_count or label_set.cell_count
    )
    return LabelFile(path, split, pages_by_pbno, checker.check(data))


class LabelChecker:
    """정답 파일의 구조를 확인하고, 값이 공고문에 실제로 있는지 검사한다."""

    def __init__(
        self,
        split: NoticeSplit,
        pages_by_pbno: dict[str, list[str]],
        fields: tuple[str, ...] = TUNE_SET.fields,
        cell_count: int = TUNE_SET.cell_count,
    ) -> None:
        """검사 기준을 정한다.

        Args:
            split: 코드가 다시 뽑은 공고. tune이 비어 있으면 파일에도 tune 키가 없어야 한다.
            pages_by_pbno: 공고 번호 -> 쪽별 텍스트.
            fields: 공고마다 있어야 할 필드.
            cell_count: 있어야 할 칸 수.
        """
        self._split = split
        self._pages_by_pbno = pages_by_pbno
        self._fields = fields
        self._cell_count = cell_count

    def check(self, data: object) -> list[LabelCell]:
        """정답 파일을 검사하고 칸 목록을 만든다.

        값이 정답 검사(근거가 그 쪽에 있다, 숫자가 근거에 있다, 거주지는 묶음·꼴·합)에 걸리면
        예외가 아니라 칸의 problems에 적는다.

        Args:
            data: JSON에서 읽은 정답 파일.

        Returns:
            공고 × 필드마다 한 칸.

        Raises:
            LabelFileError: 파일 구조가 틀렸을 때.
        """
        notices = self._read_notices(data)
        cells: list[LabelCell] = []
        for pbno in self._split.pbnos:
            cells += self._check_notice(pbno, notices.get(pbno))
        if extra := set(notices) - set(self._split.pbnos):
            raise LabelFileError(f"정답에 대상 밖의 공고가 있다: {sorted(extra)}")
        if len(cells) != self._cell_count:
            raise LabelFileError(f"칸이 {len(cells)}개다. {self._cell_count}개여야 한다")
        return cells

    def _read_notices(self, data: object) -> dict[str, object]:
        """맨 위 구조와 공고 목록을 확인하고 공고별 정답을 꺼낸다."""
        keys = ("tune", "test", "cells") if self._split.tune else ("test", "cells")
        if not isinstance(data, dict) or set(data) != set(keys):
            raise LabelFileError(f"정답 파일은 {'·'.join(keys)} 키를 가진 객체여야 한다")
        if data.get("tune", []) != self._split.tune or data["test"] != self._split.test:
            raise LabelFileError("tune·test가 다시 뽑은 목록과 다르다")
        if not isinstance(data["cells"], dict):
            raise LabelFileError("cells는 공고번호를 키로 하는 객체여야 한다")
        return data["cells"]

    def _check_notice(self, pbno: str, notice: object) -> list[LabelCell]:
        """공고 하나의 필드를 모두 검사한다."""
        if notice is None:
            raise LabelFileError(f"{pbno}: 정답에 이 공고가 없다")
        if not isinstance(notice, dict):
            raise LabelFileError(f"{pbno}: 공고의 정답은 필드를 키로 하는 객체여야 한다")
        if extra := set(notice) - set(self._fields):
            raise LabelFileError(f"{pbno}: 정답에 필드가 더 있다: {sorted(extra)}")
        cells = []
        for name in self._fields:
            if name not in notice:
                raise LabelFileError(f"{pbno}: 정답에 필드 {name}이(가) 없다")
            label = parse_quoted_value(f"{pbno} {name}", notice[name])
            if label.value is None and is_blank(label.note):
                raise LabelFileError(f"{pbno} {name}: 값이 null인 칸은 note에 찾아본 쪽을 적는다")
            cells.append(self._check_cell(pbno, name, label))
        return cells

    def _check_cell(self, pbno: str, name: str, label: QuotedValue) -> LabelCell:
        """칸 하나를 검사한다. 거주지면 코드가 고른 묶음도 적는다."""
        pages = self._pages_by_pbno[pbno]
        block = ResidentBlockFinder(pages).find() if name == RESIDENT else None
        return LabelCell(
            pbno=pbno,
            field=name,
            value=label.value,
            quote=label.quote,
            page=label.page,
            note=label.note,
            problems=tuple(find_label_problems(name, label, pages, block)),
            rule=block.rule if block and label.value is not None else None,
            block_page=block.page if block else None,
        )


def find_label_problems(
    name: str, label: QuotedValue, pages: list[str], block: ResidentBlock | None
) -> list[str]:
    """값이 있는 칸이 정답 검사에 걸리는 이유를 모은다.

    Args:
        name: 필드 이름.
        label: 정답 칸.
        pages: 그 공고의 쪽별 텍스트.
        block: 코드가 고른 거주지 묶음. 거주지가 아니거나 묶음이 없으면 None.

    Returns:
        걸린 이유. 값이 없거나 문제가 없으면 빈 목록.
    """
    if label.value is None:
        return []
    problems: list[str] = []
    is_page_in_range = 1 <= label.page <= len(pages)
    if not (is_page_in_range and is_grounded(label.quote, pages[label.page - 1])):
        problems.append(QUOTE_NOT_ON_PAGE)
    if normalize_pdf_value(name, label.value) is None:
        problems.append(NO_NORMAL_FORM)
    if missing := find_unquoted_numbers(name, label.value, label.quote):
        problems.append(f"{NUMBER_NOT_IN_QUOTE}: {', '.join(missing)}")
    if name == RESIDENT:
        problems += _find_resident_problems(label, block)
    return problems


def _find_resident_problems(label: QuotedValue, block: ResidentBlock | None) -> list[str]:
    """거주지 칸에만 하는 검사: 묶음 안의 근거인가, 꼴이 맞나, 합이 100인가."""
    problems = []
    if block:
        if not is_grounded(label.quote, block.text):
            problems.append(QUOTE_OUTSIDE_BLOCK)
    elif not any(rule_note in (label.note or "") for rule_note in _RULE_NOTES):
        problems.append(NO_RULE_NOTE)
    if not has_resident_form(label.value):
        problems.append(BAD_SHAPE)
    if is_percent_sum_off(label.value):
        problems.append(SUM_NOT_100)
    return problems
