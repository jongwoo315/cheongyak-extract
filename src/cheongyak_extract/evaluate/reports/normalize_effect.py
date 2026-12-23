"""모의 추출값 24쌍으로 정규화 효과를 잰다. 정규화 전은 `strip()` 비교다."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.evaluate.normalize import normalize
from cheongyak_extract.evaluate.truth import read_truth
from cheongyak_extract.utils.files import write_text_file
from cheongyak_extract.utils.markdown import render_table
from cheongyak_extract.utils.text import is_blank

Normalizer = Callable[[str, str], str | None]  # (필드, 값) -> 정규형


@dataclass(frozen=True)
class MockPair:
    """정답과 모의 추출값 한 쌍.

    Attributes:
        pbno: 공고 번호.
        field: 필드 이름.
        truth: 청약홈 정답.
        mock: 사람이 PDF를 보고 적은 모의 추출값.
        note: 사람이 적은 원인. fixture 칸의 `note`.
    """

    pbno: str
    field: str
    truth: str | None
    mock: str | None
    note: str | None = None

    def is_same(self, normalizer: Normalizer) -> bool:
        """정규화 뒤 두 값이 같으면 True. 한쪽이라도 비어 있으면 False.

        Args:
            normalizer: 두 값에 적용할 함수.

        Returns:
            같으면 True.
        """
        if is_blank(self.truth) or is_blank(self.mock):
            return False
        return normalizer(self.field, self.truth) == normalizer(self.field, self.mock)


def measure_normalize_effect(raw_dir: Path, fixture_path: Path, report_path: Path) -> str:
    """정규화 전·후의 일치 수를 리포트로 쓰고 화면에도 찍는다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).
        fixture_path: 모의 추출값 JSON.
        report_path: 리포트를 쓸 경로.

    Returns:
        리포트 글.
    """
    markdown = render_effect_report(load_pairs(raw_dir, fixture_path), normalize)
    write_text_file(report_path, markdown)
    print(markdown)
    return markdown


def load_pairs(
    raw_dir: Path, fixture_path: Path, fields: tuple[str, ...] = FIELDS
) -> list[MockPair]:
    """모의 추출값에 같은 공고의 정답을 붙인다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).
        fixture_path: 모의 추출값 JSON.
        fields: 짝을 만들 필드.

    Returns:
        공고 × 필드마다 한 쌍.

    Raises:
        ValueError: 모의 추출값이 비어 있을 때.
    """
    forms = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not forms:  # 빈 fixture가 「0/0, 안 맞는 쌍 없음」으로 깨끗해 보이지 않게 한다
        raise ValueError(f"모의 추출값이 비어 있다: {fixture_path}")
    pairs = []
    for pbno, form in forms.items():
        truth = read_truth(raw_dir / pbno / "detail.html")
        for name in fields:
            cell = form.get(name) or {}
            pairs.append(MockPair(pbno, name, truth[name], cell.get("value"), cell.get("note")))
    return pairs


def render_effect_report(pairs: list[MockPair], normalizer: Normalizer) -> str:
    """정규화 전·후 일치 수와, 정규화 뒤에도 안 맞는 쌍을 쓴다.

    Args:
        pairs: 모의 추출값과 정답 쌍.
        normalizer: 잴 정규화 함수.

    Returns:
        리포트 글.
    """
    summary = (
        "# 정규화 효과 측정\n\n"
        f"- 정규화 전 {count_same_pairs(pairs, _strip_value)}/{len(pairs)} (`strip()` 비교)\n"
        f"- 정규화 후 {count_same_pairs(pairs, normalizer)}/{len(pairs)}\n"
    )
    different_pairs = [pair for pair in pairs if not pair.is_same(normalizer)]
    if not different_pairs:
        return f"{summary}\n안 맞는 쌍 없음\n"
    headers = ("공고", "필드", "정답", "모의값", "정규형(정답)", "정규형(모의값)", "비고")
    rows = []
    for pair in different_pairs:
        normalized = [
            None if value is None else normalizer(pair.field, value)
            for value in (pair.truth, pair.mock)
        ]
        rows.append((pair.pbno, pair.field, pair.truth, pair.mock, *normalized, pair.note))
    return f"{summary}\n안 맞는 쌍:\n\n{render_table(headers, rows)}"


def count_same_pairs(pairs: list[MockPair], normalizer: Normalizer) -> int:
    """정규화 뒤 같은 쌍의 수.

    Args:
        pairs: 모의 추출값과 정답 쌍.
        normalizer: 두 값에 적용할 함수.

    Returns:
        같은 쌍의 수.
    """
    return sum(pair.is_same(normalizer) for pair in pairs)


def _strip_value(_field: str, value: str) -> str:
    # _field는 쓰지 않는다. normalize와 같은 자리(Normalizer)에 넣으려고 받는다
    return value.strip()
