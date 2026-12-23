"""PDF에만 적힌 필드를 LLM으로 뽑아 수동 정답으로 잰다."""

from dataclasses import dataclass
from pathlib import Path

from cheongyak_extract.constants import RESIDENT
from cheongyak_extract.errors import BadResponse, ContextExceeded
from cheongyak_extract.extract.field_extractor import BAD_CELL, BAD_JSON, NO_KEY, FieldExtractor
from cheongyak_extract.models import Ask, Extraction, ExtractionResult, SkippedNotice
from cheongyak_extract.pdf_only.field_sets import (
    RESIDENT_BLOCK_SET,
    RESIDENT_FULL_SET,
    RESIDENT_SENTENCE_SET,
    RESIDENT_TABLE_SET,
    TWO_FIELD_SET,
)
from cheongyak_extract.pdf_only.labels import (
    TEST_SET,
    TUNE_SET,
    LabelCell,
    LabelFile,
    load_label_file,
)
from cheongyak_extract.pdf_only.reports.score_report import (
    FROM_RULE,
    FROM_WHOLE,
    ScoreReport,
)
from cheongyak_extract.pdf_only.resident_block import ResidentBlockFinder
from cheongyak_extract.pdf_only.samples import NoticeSplit
from cheongyak_extract.pdf_only.scores import PdfEvalResult, ScoredCell, judge_pdf_cell
from cheongyak_extract.pdf_only.values import is_percent_sum_off
from cheongyak_extract.utils.files import write_text_file

# 응답을 못 읽은 칸이 정답 null 칸에서 「null에 비움」(맞음)으로 세어지지 않게 공고째 뺀다
_UNREADABLE_REASONS = {BAD_JSON, NO_KEY, BAD_CELL}


@dataclass(frozen=True)
class _NoticeExtraction:
    """공고 하나에서 뽑은 결과. LLM 호출이 둘이면 합친 것이다."""

    fields: dict[str, Extraction]
    blank_reasons: dict[str, str]
    source: str
    input_tokens: int


class PdfFieldEvaluator:
    """정답 파일의 공고마다 LLM에 묻고 점수 리포트를 쓴다."""

    def __init__(self, raw_dir: Path, ask: Ask, resident_ask: Ask | None = None) -> None:
        """읽을 폴더와 LLM을 정한다.

        Args:
            raw_dir: 공고 폴더들이 있는 폴더(data/raw).
            ask: 전매제한 기간과 신혼부부 소득 기준을 물을 LLM.
            resident_ask: 거주지 우선 비율을 물을 LLM. 안 주면 ask로 묻는다.
        """
        self.raw_dir = raw_dir
        self.ask = ask
        self.resident_ask = resident_ask or ask
        self._two_field_extractor = FieldExtractor(ask, TWO_FIELD_SET)
        self._resident_block_extractors = {
            1: FieldExtractor(self.resident_ask, RESIDENT_BLOCK_SET),
            2: FieldExtractor(self.resident_ask, RESIDENT_TABLE_SET),
            3: FieldExtractor(self.resident_ask, RESIDENT_SENTENCE_SET),
        }
        self._resident_full_extractor = FieldExtractor(self.resident_ask, RESIDENT_FULL_SET)

    def evaluate(
        self,
        set_name: str,
        labels_path: Path,
        report_path: Path,
        split: NoticeSplit | None = None,
        cell_count: int | None = None,
    ) -> PdfEvalResult:
        """정답 파일과 data/raw/만 읽어 점수를 쓴다. 청약홈에 요청하지 않는다.

        Args:
            set_name: tune은 기존 50건의 세 필드, test는 새 30건의 거주지만 잰다.
            labels_path: 정답 파일 경로.
            report_path: 리포트를 쓸 경로.
            split: 파일에 들어 있어야 할 공고. 안 주면 코드가 다시 뽑는다.
            cell_count: 있어야 할 칸 수. 안 주면 정답 파일의 정해진 칸 수를 쓴다.

        Returns:
            잰 칸과 건너뛴 공고.

        Raises:
            ValueError: set_name이 tune도 test도 아닐 때.
            LabelFileError: 정답 파일 구조가 틀렸을 때. LLM을 부르기 전에 난다.
        """
        label_sets = {label_set.name: label_set for label_set in (TUNE_SET, TEST_SET)}
        if set_name not in label_sets:
            raise ValueError(f"집합은 tune 또는 test다: {set_name!r}")
        label_set = label_sets[set_name]
        label_file = load_label_file(self.raw_dir, labels_path, label_set, split, cell_count)
        result = self._score_notices(label_file, asks_two_fields=label_set == TUNE_SET)
        report = ScoreReport(set_name, getattr(self.ask, "model", None), result)
        write_text_file(report_path, report.render())
        return result

    def _score_notices(self, label_file: LabelFile, asks_two_fields: bool) -> PdfEvalResult:
        """공고마다 뽑아 정답과 맞춘다. 응답을 못 쓰는 공고는 건너뛴다."""
        cells: list[ScoredCell] = []
        skipped: list[SkippedNotice] = []
        input_tokens = 0
        for pbno in label_file.split.pbnos:
            try:
                extraction = self._extract_notice(label_file.pages_by_pbno[pbno], asks_two_fields)
            except ContextExceeded as error:
                skipped.append(SkippedNotice(pbno, f"컨텍스트 한도 초과: {error}"))
                continue
            except BadResponse as error:  # 인증·한도 오류는 잡지 않고 멈춘다
                skipped.append(SkippedNotice(pbno, f"LLM 응답을 쓸 수 없음: {error}"))
                continue
            input_tokens += extraction.input_tokens
            if unreadable := _UNREADABLE_REASONS & set(extraction.blank_reasons.values()):
                reason = f"LLM 응답을 읽을 수 없음: {', '.join(sorted(unreadable))}"
                skipped.append(SkippedNotice(pbno, reason))
                continue
            cells += [
                _score_cell(label, extraction) for label in label_file.cells if label.pbno == pbno
            ]
        flagged_labels = [label for label in label_file.cells if label.problems]
        return PdfEvalResult(cells, skipped, flagged_labels, input_tokens)

    def _extract_notice(self, pages: list[str], asks_two_fields: bool) -> _NoticeExtraction:
        """거주지를 묻고, asks_two_fields면 나머지 두 필드를 전체 텍스트로 한 번 더 묻는다."""
        resident_result, source = self._extract_resident(pages)
        fields = dict(resident_result.fields)
        blank_reasons = dict(resident_result.blank_reasons)
        input_tokens = _read_input_tokens(self.resident_ask)
        if asks_two_fields:
            two_field_result = self._two_field_extractor.extract(pages)
            fields.update(two_field_result.fields)
            blank_reasons.update(two_field_result.blank_reasons)
            input_tokens += _read_input_tokens(self.ask)
        return _NoticeExtraction(fields, blank_reasons, source, input_tokens)

    def _extract_resident(self, pages: list[str]) -> tuple[ExtractionResult, str]:
        """묶음(규칙 1·2·3)이 있으면 그 묶음만, 없으면 전체 텍스트를 준다."""
        block = ResidentBlockFinder(pages).find()
        if block is None:
            return self._resident_full_extractor.extract(pages), FROM_WHOLE
        # 근거는 이 쪽, 이 묶음 안에서만 인정한다
        shown_pages = [""] * (block.page - 1) + [block.text]
        extractor = self._resident_block_extractors[block.rule]
        return extractor.extract(shown_pages, only_page=block.page), FROM_RULE[block.rule]


def _score_cell(label: LabelCell, extraction: _NoticeExtraction) -> ScoredCell:
    """정답 칸 하나에 LLM 값을 붙이고 상태를 매긴다."""
    extracted = extraction.fields[label.field]
    is_resident = label.field == RESIDENT
    return ScoredCell(
        pbno=label.pbno,
        field=label.field,
        truth=label.value,
        value=extracted.value,
        evidence=extracted.evidence,
        page=extracted.page,
        state=judge_pdf_cell(label.field, label.value, extracted.value),
        blank_reason=extraction.blank_reasons.get(label.field),
        truth_page=label.page,
        source=extraction.source if is_resident else None,
        is_sum_off=is_resident and is_percent_sum_off(extracted.value),
    )


def _read_input_tokens(ask: Ask) -> int:
    """방금 부른 LLM의 입력 토큰 수. 토큰을 세지 않는 LLM(테스트용 가짜)이면 0."""
    usage = getattr(ask, "last_usage", None)
    return usage.input_tokens if usage else 0
