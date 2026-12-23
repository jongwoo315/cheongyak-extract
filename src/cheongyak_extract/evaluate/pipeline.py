"""수집 -> PDF 텍스트 -> 추출 -> 정답 읽기 -> 리포트를 한 번에 잇는다."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

import httpx

from cheongyak_extract.collect.notice_fetcher import NoticeFetcher
from cheongyak_extract.constants import FIELDS
from cheongyak_extract.errors import Skipped, UnusableNotice
from cheongyak_extract.evaluate.metrics import Doc, FieldMetrics
from cheongyak_extract.evaluate.notice_analyzer import NoticeAnalyzer
from cheongyak_extract.evaluate.reports.eval_report import EvalReport, TextModeReport
from cheongyak_extract.models import Ask, SkippedNotice
from cheongyak_extract.utils.files import write_text_file


@dataclass(frozen=True)
class EvalResult:
    """리포트 하나를 만든 결과.

    Attributes:
        metrics: 필드별 지표. 텍스트 방식이 둘이면 합쳐서 센다.
        processed_count: 추출한 결과 수. 텍스트 방식마다 공고 하나를 한 번씩 센다.
        skipped: 건너뛴 공고와 이유.
    """

    metrics: list[FieldMetrics]
    processed_count: int
    skipped: list[SkippedNotice]


class EvalPipeline:
    """공고들을 추출하고 정답과 맞춰 리포트 파일을 쓴다."""

    def __init__(self, raw_dir: Path, report_path: Path, ask: Ask | None) -> None:
        """읽고 쓸 경로와 추출 방법을 정한다.

        Args:
            raw_dir: 공고 폴더들이 있는 폴더(data/raw).
            report_path: 리포트를 쓸 경로.
            ask: LLM을 부르는 함수. None이면 정규식으로 뽑고 OpenAI를 부르지 않는다.
        """
        self.raw_dir = raw_dir
        self.report_path = report_path
        self.ask = ask
        self._analyzer = NoticeAnalyzer(ask)

    def evaluate_latest_notices(
        self, count: int, client: httpx.Client, pause: Callable[[float], None] = time.sleep
    ) -> EvalResult:
        """청약홈 목록 첫 쪽부터 공고를 받아 count건을 추출한다.

        Args:
            count: 추출할 공고 수.
            client: 청약홈에 요청할 HTTP 클라이언트.
            pause: 요청 사이에 쉬는 함수.

        Returns:
            지표와 건너뛴 공고.
        """
        fetcher = NoticeFetcher(client, self.raw_dir, pause)
        docs: list[Doc] = []
        skipped: list[SkippedNotice] = []
        for notice in fetcher.read_latest_notices():
            if len(docs) == count:
                break
            try:
                notice_dir = fetcher.download_notice(notice)
            except Skipped as error:
                skipped.append(SkippedNotice(notice.pbno, str(error)))
                continue
            except httpx.HTTPError as error:
                reason = f"다운로드 실패: {type(error).__name__}: {error}"
                skipped.append(SkippedNotice(notice.pbno, reason))
                continue
            try:
                docs.append(self._analyzer.analyze(notice_dir))
            except UnusableNotice as error:
                skipped.append(SkippedNotice(notice.pbno, str(error)))
        return self._write_report("run 리포트", {"T0": docs}, skipped)

    def evaluate_saved_notices(
        self, pbnos: list[str], sort: bool = True, modes: tuple[str, ...] = ("T0",)
    ) -> EvalResult:
        """받아 둔 공고만 읽어 추출한다. 청약홈에 요청하지 않는다.

        Args:
            pbnos: 공고 번호.
            sort: PDF 텍스트를 읽는 순서로 뽑을지 정한다.
            modes: PDF 텍스트 방식. 방식마다 같은 공고를 따로 추출해 한 리포트에 나란히 쓴다.

        Returns:
            지표와 건너뛴 공고.
        """
        docs_by_mode: dict[str, list[Doc]] = {mode: [] for mode in modes}
        skipped: list[SkippedNotice] = []
        for pbno in pbnos:
            for mode in modes:
                notice_dir = self.raw_dir / pbno
                try:
                    docs_by_mode[mode].append(self._analyzer.analyze(notice_dir, sort, mode))
                except UnusableNotice as error:
                    reason = f"{notice_dir}: {error}"
                    if len(modes) > 1:
                        reason = f"{mode}: {reason}"
                    skipped.append(SkippedNotice(pbno, reason))
        return self._write_report("eval 리포트", docs_by_mode, skipped)

    def _write_report(
        self, title: str, docs_by_mode: dict[str, list[Doc]], skipped: list[SkippedNotice]
    ) -> EvalResult:
        """리포트를 파일로 쓰고 화면에도 찍는다."""
        docs = list(chain.from_iterable(docs_by_mode.values()))
        markdown = self._render_report(title, docs_by_mode, skipped)
        write_text_file(self.report_path, markdown)
        print(markdown)
        return EvalResult(EvalReport(docs, FIELDS).measure_fields(), len(docs), skipped)

    def _render_report(
        self, title: str, docs_by_mode: dict[str, list[Doc]], skipped: list[SkippedNotice]
    ) -> str:
        """맨 위 공고 목록, 텍스트 방식 비교, 방식마다 한 절, 건너뛴 공고 순서로 쓴다."""
        pbnos = list(dict.fromkeys(doc.pbno for doc in chain.from_iterable(docs_by_mode.values())))
        parts = [f"# {title}\n\n공고 {len(pbnos)}건: {', '.join(pbnos)}\n\n"]
        if self.ask is None:
            parts.append("추출: 정규식(regex_extract). LLM을 부르지 않았다.\n\n")
        else:
            if model := getattr(self.ask, "model", None):
                parts.append(f"모델: {model}\n\n")
            parts.append(f"{TextModeReport(docs_by_mode, FIELDS).render()}\n")
        for mode, docs in docs_by_mode.items():
            if len(docs_by_mode) > 1:
                parts.append(f"## {mode}\n\n")
            report = EvalReport(docs, FIELDS)
            section = report.render_regex_section() if self.ask is None else report.render()
            parts.append(f"{section}\n")
        if skipped:
            parts.append("건너뛴 공고:\n\n")
            parts += [f"- {notice.pbno}: {notice.reason}\n" for notice in skipped]
        return "".join(parts)
