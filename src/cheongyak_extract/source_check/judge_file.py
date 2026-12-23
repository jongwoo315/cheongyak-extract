"""HTML과 PDF 중 어느 쪽이 맞는지 jw가 채우는 판정 파일(labels/source-judge.json, #153)."""

import json
from collections import Counter
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from cheongyak_extract.errors import JudgeFileError
from cheongyak_extract.evaluate.normalize import normalize
from cheongyak_extract.quoted_value import is_page_number_or_none
from cheongyak_extract.source_check.truth_cells import TruthCell, is_quote_found
from cheongyak_extract.utils.files import write_text_file

VERDICTS = ("HTML", "PDF", "둘 다", "둘 다 아님")  # jw 칸이 받는 값. 비어 있으면 null
_MATERIALS = ("html", "pdf", "quote", "page", "llm")  # jw가 판정할 때 보는 값


@dataclass(frozen=True)
class JudgeRow:
    """판정할 칸 하나. 필드 순서가 JSON 키 순서다.

    Attributes:
        pbno: 공고 번호.
        field: 필드 이름.
        html: 청약홈 상세 HTML의 값.
        pdf: 공고문 PDF에서 읽어 적은 값.
        quote: PDF 값이 적힌 문장.
        page: 그 문장이 있는 쪽 번호.
        llm: LLM이 채운 값. 틀리게 채운 칸 표에 없으면 HTML 값과 같다고 본다.
        jw: jw의 판정. VERDICTS 중 하나이고, 판정 전이면 None.
        jw_note: jw가 적은 메모.
    """

    pbno: str
    field: str
    html: str | None
    pdf: str | None
    quote: str | None
    page: int | None
    llm: str | None
    jw: str | None = None
    jw_note: str | None = None

    @property
    def key(self) -> tuple[str, str]:
        """칸을 찾는 키."""
        return self.pbno, self.field

    @property
    def has_missing_material(self) -> bool:
        """jw가 판정할 때 볼 값 중 비어 있는 것이 있으면 True."""
        return any(getattr(self, name) is None for name in _MATERIALS)


@dataclass(frozen=True)
class JudgeResult:
    """판정할 칸을 고르고 판정 파일을 읽은 결과.

    Attributes:
        rows: 판정할 칸. jw 칸까지 들어 있다.
        total: 대조한 전체 칸 수.
        ungrounded: 근거 문장을 그 쪽에서 못 찾은 칸.
        dropped: 파일에는 있는데 정규화로 세 값이 같아져 이번에 안 고른 칸.
    """

    rows: list[JudgeRow]
    total: int
    ungrounded: list[JudgeRow]
    dropped: list[JudgeRow]


class JudgeFile:
    """이미 만들어진 판정 파일. jw가 쓴 값은 읽기만 하고 고치지 않는다."""

    def __init__(self, rows: list[JudgeRow]) -> None:
        """파일의 칸을 받아 둔다.

        Args:
            rows: 파일에 적힌 칸.

        Raises:
            JudgeFileError: 같은 칸이 두 번 있을 때.
        """
        key_counts = Counter(row.key for row in rows)
        duplicated = sorted(
            f"{pbno} {name}" for (pbno, name), count in key_counts.items() if count > 1
        )
        if duplicated:
            raise JudgeFileError(f"판정 파일에 같은 칸이 두 번 있다: {duplicated}")
        self.rows = rows
        self._row_by_key = {row.key: row for row in rows}

    @classmethod
    def read(cls, path: Path) -> "JudgeFile":
        """판정 파일을 읽고 칸마다 형식과 jw 값을 검사한다.

        Args:
            path: 판정 파일 경로.

        Returns:
            읽은 판정 파일.

        Raises:
            JudgeFileError: 형식이 틀렸거나 jw 값이 정해진 값이 아닐 때.
        """
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise JudgeFileError("판정 파일의 맨 위는 칸 목록이어야 한다")
        return cls([_parse_row(number, raw) for number, raw in enumerate(data, start=1)])

    def attach_verdicts(self, picked: list[JudgeRow]) -> list[JudgeRow]:
        """이번에 고른 칸에 파일의 jw 판정과 메모를 붙인다.

        파일에는 있는데 이번에 안 고른 칸은 여기서 다루지 않는다. find_dropped_rows가 다룬다.

        Args:
            picked: 이번에 고른 칸.

        Returns:
            jw 칸까지 채운 칸.

        Raises:
            JudgeFileError: 고른 칸이 파일에 없거나, jw가 본 값이 이번에 읽은 값과 다를 때.
        """
        if unseen := sorted({row.key for row in picked} - set(self._row_by_key)):
            names = [f"{pbno} {name}" for pbno, name in unseen]
            raise JudgeFileError(
                f"이번에 고른 칸이 판정 파일에 없다. jw가 아직 안 본 칸이다: {names}"
            )
        judged = []
        for row in picked:
            saved = self._row_by_key[row.key]
            _require_same_materials(saved, row)
            judged.append(replace(row, jw=saved.jw, jw_note=saved.jw_note))
        return judged

    def find_dropped_rows(
        self,
        cells: list[TruthCell],
        llm_values: dict[tuple[str, str], str | None],
        picked: list[JudgeRow],
    ) -> list[JudgeRow]:
        """파일에는 있는데 이번에 안 고른 칸. 정규화로 세 값이 같아져 판정할 칸에서 빠졌다.

        Args:
            cells: 대조한 칸.
            llm_values: 틀리게 채운 칸 표의 추출값.
            picked: 이번에 고른 칸.

        Returns:
            파일에 적힌 그대로의 칸.

        Raises:
            JudgeFileError: 대조하지 않은 칸이거나, jw가 본 값이 지금 값과 다르거나, 세 값이
                같은데 jw가 한쪽이 틀렸다고 판정했을 때.
        """
        current = {(cell.pbno, cell.field): _build_row(cell, llm_values) for cell in cells}
        picked_keys = {row.key for row in picked}
        dropped = [row for row in self.rows if row.key not in picked_keys]
        for row in dropped:
            if row.key not in current:
                raise JudgeFileError(
                    f"{row.pbno} {row.field}: 판정 파일의 칸이 이번에 대조한 칸에 없다"
                )
            _require_same_materials(row, current[row.key])
            if row.jw not in (None, "둘 다"):
                raise JudgeFileError(
                    f"{row.pbno} {row.field}: 정규화로 세 값이 같아졌는데 "
                    f"jw 판정이 {row.jw!r}이다. "
                    "같은 칸으로 세면 합계가 틀리니 jw가 다시 본다"
                )
        return dropped


def pick_judge_rows(
    cells: list[TruthCell], llm_values: dict[tuple[str, str], str | None]
) -> list[JudgeRow]:
    """HTML 값·PDF 값·LLM 값이 정규화 뒤 하나라도 다른 칸을 고른다.

    Args:
        cells: 대조한 칸.
        llm_values: 틀리게 채운 칸 표의 추출값. 표에 없는 칸은 HTML 값과 같다고 본다.

    Returns:
        판정 전인 칸.

    Raises:
        ValueError: llm_values에 대조하지 않은 칸이 있을 때. 그 행이 말없이 빠지지 않게 한다.
    """
    if extra := sorted(set(llm_values) - {(cell.pbno, cell.field) for cell in cells}):
        raise ValueError(f"틀리게 채운 칸 표에 대조한 {len(cells)}칸에 없는 칸이 있다: {extra}")
    rows = [_build_row(cell, llm_values) for cell in cells]
    return [
        row
        for row in rows
        if len({normalize(row.field, value) for value in (row.html, row.pdf, row.llm)}) > 1
    ]


def _build_row(cell: TruthCell, llm_values: dict[tuple[str, str], str | None]) -> JudgeRow:
    llm_value = llm_values.get((cell.pbno, cell.field), cell.html)
    return JudgeRow(cell.pbno, cell.field, cell.html, cell.pdf, cell.quote, cell.page, llm_value)


def find_ungrounded_rows(
    rows: list[JudgeRow], pages_by_pbno: dict[str, list[str]]
) -> list[JudgeRow]:
    """근거 문장이 있는데 적힌 쪽에서 못 찾은 칸. 근거 문장이 없는 칸은 여기 안 센다.

    Args:
        rows: 판정할 칸.
        pages_by_pbno: 공고 번호 -> 쪽별 텍스트.

    Returns:
        근거 문장을 못 찾은 칸.
    """
    return [row for row in rows if not is_quote_found(row.quote, row.page, pages_by_pbno[row.pbno])]


def write_judge_rows(path: Path, rows: list[JudgeRow]) -> None:
    """판정 파일을 새로 만든다.

    Args:
        path: 판정 파일 경로.
        rows: 판정 전인 칸.
    """
    data = [asdict(row) for row in rows]
    write_text_file(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _parse_row(number: int, raw: object) -> JudgeRow:
    """판정 파일의 칸 하나를 검사하고 읽는다. number는 1부터 세는 순서다."""
    keys = {field.name for field in fields(JudgeRow)}
    if not isinstance(raw, dict) or set(raw) != keys:
        raise JudgeFileError(
            f"판정 파일 {number}번째 칸: {sorted(keys)} 키를 모두 가진 객체여야 한다"
        )
    where = f"{raw['pbno']} {raw['field']}"
    if not all(isinstance(raw[key], str) for key in ("pbno", "field")):
        raise JudgeFileError(f"{where}: pbno·field는 문자열이어야 한다")
    for key in ("html", "pdf", "quote", "llm", "jw_note"):
        if raw[key] is not None and not isinstance(raw[key], str):
            raise JudgeFileError(f"{where}: {key}는 문자열이거나 null이어야 한다")
    if not is_page_number_or_none(raw["page"]):
        raise JudgeFileError(f"{where}: page는 1 이상의 정수이거나 null이어야 한다")
    if raw["jw"] is not None and raw["jw"] not in VERDICTS:
        raise JudgeFileError(
            f"{where}: jw는 {' / '.join(VERDICTS)} 중 하나이거나 null이어야 한다: {raw['jw']!r}"
        )
    return JudgeRow(**raw)


def _require_same_materials(saved: JudgeRow, current: JudgeRow) -> None:
    """jw가 본 값이 이번에 읽은 값과 다르면 그 판정을 새 값에 붙이지 않고 멈춘다."""
    for name in _MATERIALS:
        saved_value, current_value = getattr(saved, name), getattr(current, name)
        if saved_value != current_value:
            raise JudgeFileError(
                f"{current.pbno} {current.field}: jw가 본 {name} 값이 이번에 읽은 값과 다르다. "
                "jw 판정을 새 값에 붙이지 않는다"
                f"(파일 {saved_value!r}, 이번 {current_value!r})"
            )
