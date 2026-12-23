"""정답을 적을 공고를 뽑는다. 시드를 고정해 언제 뽑아도 같은 목록이 나온다."""

import random
from dataclasses import dataclass
from pathlib import Path

from cheongyak_extract.collect.raw_check import summarize_raw_dir
from cheongyak_extract.pdf_text import has_text

NOTICE_COUNT, TUNE_COUNT = 50, 20  # 50건 중 앞 20건이 다듬는 공고, 나머지 30건이 재는 공고
SEED = 152
RESIDENT_NOTICE_COUNT = 30  # 거주지 칸만 적는 새 공고
RESIDENT_SEED = 1522


@dataclass(frozen=True)
class NoticeSplit:
    """정답 파일 하나에 든 공고.

    Attributes:
        tune: 다듬는 공고 번호.
        test: 재는 공고 번호.
    """

    tune: list[str]
    test: list[str]

    @property
    def pbnos(self) -> list[str]:
        """다듬는 공고와 재는 공고를 이은 목록."""
        return [*self.tune, *self.test]


def list_readable_pbnos(raw_dir: Path) -> list[str]:
    """수집된 공고 중 PDF에 텍스트가 있는 것. 텍스트 없는 스캔 PDF(2026000235)는 뺀다.

    Args:
        raw_dir: 공고 폴더들이 있는 폴더(data/raw).

    Returns:
        공고 번호.
    """
    collected = summarize_raw_dir(raw_dir).collected
    return [pbno for pbno in collected if has_text(raw_dir / pbno / "notice.pdf")]


def pick_notices(
    pbnos: list[str], count: int = NOTICE_COUNT, tune_count: int = TUNE_COUNT
) -> NoticeSplit:
    """기존 50건을 뽑는다.

    Args:
        pbnos: 뽑을 수 있는 공고 번호. 순서는 상관없다.
        count: 뽑을 공고 수.
        tune_count: 그중 앞에서부터 다듬는 공고로 쓸 수.

    Returns:
        뽑은 공고.
    """
    sample = random.Random(SEED).sample(sorted(pbnos), count)
    return NoticeSplit(sample[:tune_count], sample[tune_count:])


def pick_resident_notices(
    pbnos: list[str], used: list[str], count: int = RESIDENT_NOTICE_COUNT
) -> NoticeSplit:
    """기존 50건과 겹치지 않는 새 공고를 뽑는다. 전부 재는 공고다.

    Args:
        pbnos: 뽑을 수 있는 공고 번호. 순서는 상관없다.
        used: 뺄 공고 번호(기존 50건).
        count: 뽑을 공고 수.

    Returns:
        뽑은 공고. tune은 비어 있다.
    """
    unused = sorted(set(pbnos) - set(used))
    return NoticeSplit([], random.Random(RESIDENT_SEED).sample(unused, count))
