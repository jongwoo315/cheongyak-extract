"""받아 둔 공고 하나를 PDF 텍스트 -> 추출 -> 정답 읽기까지 잇는다."""

from pathlib import Path

from cheongyak_extract.errors import BadResponse, ContextExceeded, UnusableNotice
from cheongyak_extract.evaluate.metrics import Doc
from cheongyak_extract.evaluate.truth import read_truth
from cheongyak_extract.extract.field_extractor import DEFAULT_RULE, FieldExtractor
from cheongyak_extract.extract.regex_extract import regex_extract
from cheongyak_extract.models import Ask
from cheongyak_extract.pdf_text import read_pages
from cheongyak_extract.utils.text import is_blank


class NoticeAnalyzer:
    """공고 폴더(data/raw/<공고번호>/)를 읽어 Doc을 만든다."""

    def __init__(self, raw_dir: Path, ask: Ask | None) -> None:
        """읽을 폴더와 추출 방법을 정한다.

        Args:
            raw_dir: 공고 폴더들이 있는 폴더(data/raw).
            ask: LLM을 부르는 함수. None이면 LLM 대신 정규식으로 뽑는다.
        """
        self._raw_dir = raw_dir
        self._extractor = FieldExtractor(ask) if ask else None

    def analyze(self, pbno: str, sort: bool = True, mode: str = "T0") -> Doc:
        """공고 하나에서 필드를 뽑고 정답을 붙인다.

        Args:
            pbno: 공고 번호.
            sort: PDF 텍스트를 읽는 순서로 뽑을지 정한다.
            mode: PDF 텍스트 방식. constants.TEXT_MODES 중 하나.

        Returns:
            정답과 추출 결과.

        Raises:
            UnusableNotice: 파일이 없거나, PDF를 읽을 수 없거나, LLM 응답을 쓸 수 없을 때.
        """
        notice_dir = self._raw_dir / pbno
        for name in ("detail.html", "notice.pdf"):
            if not (notice_dir / name).exists():
                raise UnusableNotice(f"{name} 없음")
        pages = self._read_notice_pages(notice_dir / "notice.pdf", sort, mode)
        truth = read_truth(notice_dir / "detail.html")
        if self._extractor is None:
            return Doc(pbno, truth, regex_extract(pages), pages)
        try:
            results = self._extractor.extract_by_rule(pages)
        except ContextExceeded as error:
            raise UnusableNotice(f"컨텍스트 한도 초과: {error}") from error
        except BadResponse as error:
            # 이 공고의 응답만 못 쓴다. 인증·한도 오류는 잡지 않고 멈춘다
            raise UnusableNotice(f"LLM 응답을 쓸 수 없음: {error}") from error
        chosen = results[DEFAULT_RULE]
        return Doc(
            pbno=pbno,
            truth=truth,
            extracted=chosen.fields,
            pages=pages,
            blank_reasons=chosen.blank_reasons,
            usage=self._extractor.last_usage,
            results_by_rule=results,
        )

    def _read_notice_pages(self, pdf_path: Path, sort: bool, mode: str) -> list[str]:
        try:
            pages = read_pages(pdf_path, sort=sort, tables=mode == "T1")
        except Exception as error:  # 열기·텍스트 뽑기 실패가 한 가지 예외가 아니다(#146 리뷰 13)
            raise UnusableNotice(f"PDF를 열 수 없음: {error}") from error
        if all(is_blank(page) for page in pages):
            raise UnusableNotice("텍스트 없음(스캔 PDF로 보임)")
        return pages
