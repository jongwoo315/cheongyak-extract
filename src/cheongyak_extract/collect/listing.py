"""청약홈 목록·상세 페이지를 읽는다. 요청은 보내지 않는다(요청은 notice_fetcher.py)."""

import re
from dataclasses import dataclass
from urllib.parse import unquote

from bs4 import BeautifulSoup

BASE_URL = "https://www.applyhome.co.kr/ai/aia"
DETAIL_URL = f"{BASE_URL}/selectAPTLttotPblancDetail.do"


@dataclass(frozen=True)
class ListedNotice:
    """목록 한 줄에 있는 공고.

    Attributes:
        house_manage_no: 주택관리번호.
        pbno: 공고번호. data/raw/ 아래 폴더 이름이 된다.
        house_name: 단지 이름.
    """

    house_manage_no: str
    pbno: str
    house_name: str

    def to_form(self) -> dict[str, str]:
        """상세 페이지를 요청할 때 보내는 폼 값을 만든다."""
        return {
            "houseManageNo": self.house_manage_no,
            "pblancNo": self.pbno,
            "houseNm": self.house_name,
        }


def build_list_url(page: int) -> str:
    """목록 page쪽의 주소를 만든다. 쪽은 1부터 센다.

    Args:
        page: 목록 쪽 번호.

    Returns:
        그 쪽의 주소.
    """
    return f"{BASE_URL}/selectAPTLttotPblancListView.do?pageIndex={page}"


def parse_notice_list(html: str) -> list[ListedNotice]:
    """목록 HTML에서 공고를 표에 나온 순서대로 읽는다.

    Args:
        html: 목록 화면 HTML.

    Returns:
        공고 목록.
    """
    soup = BeautifulSoup(html, "html.parser")
    return [
        ListedNotice(row["data-hmno"], row["data-pbno"], row["data-honm"])
        for row in soup.select("tr[data-pbno]")
    ]


def find_attachment_urls(detail_html: str) -> list[str]:
    """상세 HTML에서 공고문 첨부 파일의 주소를 찾는다.

    Args:
        detail_html: 상세 화면 HTML.

    Returns:
        첨부 파일 주소. 링크가 없으면 빈 목록.
    """
    soup = BeautifulSoup(detail_html, "html.parser")
    return [link["href"] for link in soup.select("a[href*='getAtchmnfl.do']")]


def parse_attachment_filename(content_disposition: str | None) -> str | None:
    """응답 헤더 content-disposition에서 파일 이름을 읽는다. 없으면 None.

    Args:
        content_disposition: 응답 헤더 값.

    Returns:
        파일 이름.
    """
    # 응답마다 `filename="..."`과 `filename*=UTF-8''...` 두 꼴이 섞여 온다
    match = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", content_disposition or "")
    return unquote(match.group(1)) if match else None


def is_pdf(filename: str | None, body: bytes) -> bool:
    """파일 이름이 .pdf로 끝나거나 본문이 PDF 머리글로 시작하면 True.

    Args:
        filename: 파일 이름. 모르면 None.
        body: 받은 파일 내용.

    Returns:
        PDF로 볼 수 있으면 True.
    """
    return bool(filename and filename.lower().endswith(".pdf")) or body.startswith(b"%PDF-")
