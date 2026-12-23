"""청약홈에서 공고를 받아 data/raw/에 저장한다. 요청은 순서대로, 사이마다 2초 쉰다."""

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from cheongyak_extract.collect.listing import (
    DETAIL_URL,
    ListedNotice,
    build_list_url,
    find_attachment_urls,
    is_pdf,
    parse_attachment_filename,
    parse_notice_list,
)
from cheongyak_extract.errors import BadPdf, FetchStopped, Skipped
from cheongyak_extract.models import SkippedNotice
from cheongyak_extract.pdf_text import find_pdf_problem

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
PAUSE_SECONDS = 2
RETRY_PAUSES = (5, 15)  # 5xx·타임아웃·연결 끊김이면 이만큼 쉬고 다시 보낸다. 2초 대신이다
BLOCK_CODES = (403, 429)
MAX_BLOCKS_IN_A_ROW = 3
ALWAYS_SKIP = {"2026000531"}  # 공고문 링크가 없는 공고(설계 §다듬는 데 쓰는 공고와 재는 공고)


@dataclass(frozen=True)
class FetchResult:
    """수집 한 번의 결과.

    Attributes:
        fetched: 이번에 받은 공고번호.
        skipped: 건너뛴 공고와 이유.
        stopped: 다 못 채우고 멈춘 이유. 채웠으면 None.
        retries: 다시 보낸 요청 수. 키는 list·detail·pdf.
    """

    fetched: list[str]
    skipped: list[SkippedNotice]
    stopped: str | None
    retries: dict[str, int] = field(default_factory=dict)


class NoticeFetcher:
    """청약홈에서 공고를 받아 raw_dir/<공고번호>/에 쓴다.

    인스턴스 하나가 수집 한 번이다. 받은 공고와 다시 보낸 횟수를 인스턴스에 쌓는다.
    """

    def __init__(
        self, client: httpx.Client, raw_dir: Path, pause: Callable[[float], None] = time.sleep
    ) -> None:
        """수집에 쓸 것을 받아 둔다.

        Args:
            client: 요청을 보낼 HTTP 클라이언트.
            raw_dir: 받은 파일을 쓸 폴더.
            pause: 초를 받아 쉬는 함수. 테스트에서 바꿔 넣는다.
        """
        self.raw_dir = raw_dir
        self._client = client
        self._pause = pause
        self._retries: Counter[str] = Counter()
        self._fetched: list[str] = []
        self._skipped: list[SkippedNotice] = []
        self._seen_pbnos: set[str] = set()
        self._blocks_in_a_row = 0

    def fetch_notices(self, start_page: int, count: int) -> FetchResult:
        """목록 start_page쪽부터 PDF가 있는 공고를 count건 받는다.

        열리는 notice.pdf가 이미 있는 공고와 ALWAYS_SKIP은 요청 없이 건너뛴다. 403·429(목록 요청
        포함)가 MAX_BLOCKS_IN_A_ROW번 연속이면 멈춘다. 그 사이에 막힘이 아닌 결과(받음·링크 없음·
        500·타임아웃)가 한 번이라도 끼면 연속이 끊긴다. 목록 요청이 막힘이 아닌 이유로 실패하면
        바로 멈춘다.

        Args:
            start_page: 처음 읽을 목록 쪽. 1부터 센다.
            count: 새로 받을 공고 수.

        Returns:
            받은 공고, 건너뛴 공고, 멈춘 이유, 다시 보낸 횟수.
        """
        page = start_page
        stopped = None
        try:
            while len(self._fetched) < count:
                self._fetch_page(page, count)
                page += 1
        except FetchStopped as stop:
            stopped = str(stop)
        return FetchResult(self._fetched, self._skipped, stopped, dict(self._retries))

    def read_latest_notices(self) -> list[ListedNotice]:
        """목록 1쪽의 공고를 읽는다. 실패해도 다시 보내지 않는다.

        Raises:
            httpx.HTTPError: 요청이 실패했을 때.
        """
        self._pause(PAUSE_SECONDS)
        response = self._client.get(build_list_url(1))
        response.raise_for_status()
        return parse_notice_list(response.text)

    def download_notice(self, notice: ListedNotice) -> Path:
        """공고 하나의 상세 HTML과 공고문 PDF를 받아 저장한다.

        Args:
            notice: 목록에서 읽은 공고.

        Returns:
            파일을 쓴 폴더(raw_dir/<공고번호>/).

        Raises:
            Skipped: 상세에 공고문 링크가 없거나 첨부가 PDF가 아닐 때.
            BadPdf: 받은 PDF가 열리지 않을 때.
            httpx.HTTPError: 다시 보낸 뒤에도 요청이 실패했을 때.
        """
        notice_dir = self.raw_dir / notice.pbno
        detail_html = self._save_detail(notice, notice_dir)
        attachment_urls = find_attachment_urls(detail_html)
        if not attachment_urls:
            raise Skipped("상세에 공고문 링크 없음")
        for url in attachment_urls:
            response = self._send_with_retry("GET", url, kind="pdf")
            filename = parse_attachment_filename(response.headers.get("content-disposition"))
            if is_pdf(filename, response.content):
                self._save_pdf(response.content, notice_dir)
                return notice_dir
        raise Skipped("첨부가 PDF가 아님")

    def _fetch_page(self, page: int, count: int) -> None:
        """목록 한 쪽의 공고를 차례로 받는다. count건을 채우면 그만둔다."""
        for notice in self._read_unseen_notices(page):
            if len(self._fetched) == count:
                return
            self._seen_pbnos.add(notice.pbno)
            if notice.pbno not in ALWAYS_SKIP and not self._has_readable_pdf(notice.pbno):
                self._fetch_or_skip(notice)

    def _read_unseen_notices(self, page: int) -> list[ListedNotice]:
        """목록 한 쪽에서 아직 안 본 공고를 읽는다. 하나도 없으면 멈춘다."""
        notices = parse_notice_list(self._request_list(page).text)
        unseen = [notice for notice in notices if notice.pbno not in self._seen_pbnos]
        if unseen:
            return unseen
        if not self._seen_pbnos:  # 한 건도 못 본 채 비었다면 끝이 아니라 차단·마크업 변경이다
            raise FetchStopped(f"목록 {page}쪽이 비어 있음(차단·마크업 변경 의심)")
        raise FetchStopped("목록 끝")

    def _request_list(self, page: int) -> httpx.Response:
        """목록 한 쪽을 받는다. 막히면 같은 쪽을 다시 요청한다."""
        while True:
            try:
                response = self._send_with_retry("GET", build_list_url(page), kind="list")
            except httpx.HTTPStatusError as error:
                if error.response.status_code not in BLOCK_CODES:
                    raise FetchStopped(f"목록 {page}쪽 요청 실패: {error}") from error
                self._count_block(error.response.status_code)
            except httpx.HTTPError as error:
                raise FetchStopped(
                    f"목록 {page}쪽 요청 실패: {type(error).__name__}: {error}"
                ) from error
            else:
                self._blocks_in_a_row = 0
                return response

    def _count_block(self, status_code: int) -> None:
        """막힌 횟수를 센다. 연속으로 MAX_BLOCKS_IN_A_ROW번이면 멈춘다."""
        self._blocks_in_a_row += 1
        if self._blocks_in_a_row == MAX_BLOCKS_IN_A_ROW:
            raise FetchStopped(f"{status_code} {self._blocks_in_a_row}번 연속")

    def _has_readable_pdf(self, pbno: str) -> bool:
        pdf_path = self.raw_dir / pbno / "notice.pdf"
        return pdf_path.exists() and find_pdf_problem(pdf_path) is None

    def _fetch_or_skip(self, notice: ListedNotice) -> None:
        """공고 하나를 받는다. 못 받으면 이유를 적고 넘어간다."""
        try:
            self.download_notice(notice)
        except Skipped as error:  # BadPdf도 여기서 건너뜀으로 센다
            self._skipped.append(SkippedNotice(notice.pbno, str(error)))
        except httpx.HTTPStatusError as error:
            status_code = error.response.status_code
            self._skipped.append(SkippedNotice(notice.pbno, f"다운로드 실패: {status_code}"))
            if status_code in BLOCK_CODES:
                self._count_block(status_code)
                return
        except httpx.HTTPError as error:
            reason = f"다운로드 실패: {type(error).__name__}: {error}"
            self._skipped.append(SkippedNotice(notice.pbno, reason))
        else:
            self._fetched.append(notice.pbno)
        self._blocks_in_a_row = 0

    def _save_detail(self, notice: ListedNotice, notice_dir: Path) -> str:
        """상세 페이지를 받아 detail.html로 쓰고 그 내용을 돌려준다."""
        response = self._send_with_retry("POST", DETAIL_URL, kind="detail", data=notice.to_form())
        notice_dir.mkdir(parents=True, exist_ok=True)
        (notice_dir / "detail.html").write_text(response.text, encoding="utf-8")
        return response.text

    def _save_pdf(self, content: bytes, notice_dir: Path) -> None:
        """PDF가 열리는지 확인한 뒤 notice.pdf로 쓴다. 안 열리면 지우고 BadPdf를 던진다."""
        # 끊긴 바이트가 notice.pdf로 남으면 다음 실행이 건너뛴다(#147 리뷰 defer 7)
        part_path = notice_dir / "notice.pdf.part"
        part_path.write_bytes(content)
        if problem := find_pdf_problem(part_path):
            part_path.unlink()
            raise BadPdf(f"열리지 않는 PDF: {problem}")
        part_path.replace(notice_dir / "notice.pdf")

    def _send_with_retry(
        self, method: str, url: str, kind: str, data: dict[str, str] | None = None
    ) -> httpx.Response:
        """요청 앞에 2초 쉰다. 5xx·타임아웃·연결 끊김이면 RETRY_PAUSES만큼 쉬고 다시 보낸다.

        403·429·그 밖의 4xx는 다시 보내지 않는다.

        Args:
            method: HTTP 메서드.
            url: 요청할 주소.
            kind: 무엇을 받는 요청인지(list·detail·pdf). 다시 보낸 횟수를 이 이름으로 센다.
            data: 폼 값.

        Returns:
            성공한 응답.

        Raises:
            httpx.HTTPError: 마지막 시도까지 실패했거나 다시 보내지 않는 상태 코드일 때.
        """
        pauses = (PAUSE_SECONDS, *RETRY_PAUSES)
        for attempt, seconds in enumerate(pauses):
            is_last = attempt == len(pauses) - 1
            if attempt:
                self._retries[kind] += 1
            self._pause(seconds)
            try:
                response = self._client.request(method, url, data=data)
            except httpx.TransportError:
                if is_last:
                    raise
                continue
            if response.status_code >= 500 and not is_last:
                continue
            response.raise_for_status()
            return response
        raise AssertionError("unreachable")  # 마지막 시도는 위에서 돌려주거나 던진다


def open_client() -> httpx.Client:
    """청약홈에 요청을 보낼 HTTP 클라이언트를 연다."""
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True)
