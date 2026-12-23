"""거주지 우선 비율을 읽을 곳을 공고문에서 잘라 낸다. 규칙은 설계(#152·#179) §고르는 규칙."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

# 규칙 1. 「2순위 : ①지역」 줄은 일반공급 절에만 있다. 특별공급 절에는 없다
_RANK_LINE = re.compile(r"2\s*순위\s*:\s*\[?\s*①\s*지역")
_AREA_LINE = re.compile(r"(?:^\s*|[■￭•▌]\s*)①\s*지역")  # 머리 기호는 있어도 없어도 된다
_MAX_LINES_TO_AREA = 3  # 순위 줄 아래 글이 든 줄 이 수 안에 ①지역 줄이 온다. 빈 줄은 안 센다
_MAX_TEXT_LINES = 5  # 규칙 1 묶음은 ①지역 줄부터 글이 든 줄 이 수까지. 빈 줄은 안 센다
_HEAD_MARKS = tuple("■￭•▌※")

# 규칙 2. 제목 줄은 「기준」으로 끝난다. 「…공급기준(8페이지)에 따라」 같은 안내 문장은
# 뒤에 말이 더 있다
_TABLE_TITLE = re.compile(r"지역\s*우선\s*공급(?:물량\s*배정)?\s*기준\s*$")
_TABLE_LINES = 20  # 제목 줄부터 이 줄 수까지, 같은 쪽 안에서

# 규칙 3
_SENTENCE = re.compile(r"경쟁이\s*있(?:을|는)\s*경우[^.]{0,80}?거주자(?:가|를|에게|에)?\s*우선")
# 일반공급 절 제목 줄: 줄 처음(앞 공백 허용)에 번호(1~2자리 숫자·로마 숫자) + 「일반공급」,
# 그 뒤가 「(」·줄 끝·「신청」
_GENERAL_TITLE = re.compile(r"^\s*(?:\d{1,2}|[IVXⅠ-Ⅻ]+)[.)]?\s*일반공급\s*(?:\(|$|신청)")
_TOC_TAIL = re.compile(r"[.·…ㆍ]{2,}\s*\d+\s*$")  # 목차 줄 끝의 점선 + 쪽 번호. 제목 줄이 아니다


@dataclass(frozen=True)
class ResidentBlock:
    """거주지 우선 비율이 적힌 부분.

    Attributes:
        page: 있는 쪽 번호. 1부터 센다.
        text: 잘라 낸 글.
        rule: 찾은 규칙. 1 일반공급 ①지역 묶음, 2 지역우선 공급기준 표, 3 해당지역 우선 문장.
    """

    page: int
    text: str
    rule: int


@dataclass(frozen=True, order=True)
class LinePosition:
    """줄의 위치. 둘 다 1부터 센다. 문서에서 앞에 나온 줄이 더 작다."""

    page: int
    line: int


@dataclass(frozen=True)
class RuleLineCounts:
    """세 규칙이 찾는 줄이 텍스트에 몇 줄 있나.

    Attributes:
        rank_lines: 규칙 1의 「2순위 : ①지역」 줄.
        area_lines: 규칙 1의 「①지역」 줄.
        title_lines: 규칙 2의 「지역우선 공급기준」 제목 줄.
        sentences: 규칙 3의 문장. 규칙 3처럼 일반공급 절 제목 줄 아래만 센다.
    """

    rank_lines: int
    area_lines: int
    title_lines: int
    sentences: int


@dataclass(frozen=True)
class _PageLine:
    page: int
    text: str


class ResidentBlockFinder:
    """공고문 하나에서 거주지 우선 비율을 읽을 묶음을 찾는다."""

    def __init__(self, pages: list[str]) -> None:
        """공고문을 받아 둔다.

        Args:
            pages: 쪽 순서대로 놓은 공고문 텍스트.
        """
        self._pages = pages
        # 쪽을 넘는 묶음을 찾으려고 모든 쪽의 줄을 한 목록으로 잇는다
        self._lines: list[_PageLine] = []
        for page_number, page in enumerate(pages, start=1):
            self._lines += [_PageLine(page_number, line) for line in page.split("\n")]

    def find(self) -> ResidentBlock | None:
        """규칙 1 -> 2 -> 3 순서로 처음 걸리는 묶음을 찾는다.

        Returns:
            찾은 묶음. 세 규칙 모두 못 찾으면 None.
        """
        return (
            self._find_general_area_block()
            or self._find_region_table()
            or self._find_priority_sentence()
        )

    def find_general_title(self) -> LinePosition | None:
        """문서에서 처음 나온 일반공급 절 제목 줄의 위치. 없으면 None."""
        for page_number, page in enumerate(self._pages, start=1):
            for line_number, line in enumerate(page.split("\n"), start=1):
                if _GENERAL_TITLE.search(line) and not _TOC_TAIL.search(line):
                    return LinePosition(page_number, line_number)
        return None

    def count_rule_lines(self) -> RuleLineCounts:
        """세 규칙이 찾는 줄을 센다.

        묶음을 못 찾은 공고에서 줄이 정말 없는지, 있는데 못 찾은 것인지 구분하는 데 쓴다.
        """
        return RuleLineCounts(
            rank_lines=self._count_lines(_RANK_LINE),
            area_lines=self._count_lines(_AREA_LINE),
            title_lines=self._count_lines(_TABLE_TITLE),
            sentences=sum(1 for _ in self._iterate_priority_sentences()),
        )

    def _find_general_area_block(self) -> ResidentBlock | None:
        """규칙 1: 「2순위 : ①지역」 줄 바로 아래의 「①지역」 묶음."""
        for index, line in enumerate(self._lines):
            if _RANK_LINE.search(line.text):
                area_index = self._find_area_line(index + 1)
                if area_index is not None:
                    return self._cut_area_block(area_index)
        return None

    def _find_area_line(self, start: int) -> int | None:
        """start 줄부터 글이 든 3줄 안에서 「①지역」 줄의 번호를 찾는다. 쪽을 넘어 찾는다."""
        text_line_count = 0
        for index in range(start, len(self._lines)):
            line = self._lines[index].text
            if not line.strip():
                continue
            mark = _AREA_LINE.search(line)
            # 뒤에 ②가 있으면 순위 줄이 줄을 넘어 이어진 것이다
            if mark and "②" not in line[mark.start() :]:
                return index
            text_line_count += 1
            if text_line_count == _MAX_LINES_TO_AREA:
                return None
        return None

    def _cut_area_block(self, start: int) -> ResidentBlock:
        """「①지역」 줄부터 다음 머리 기호 줄이나 「②」가 든 줄 앞까지 자른다.

        끝 줄이 안 나와도 글이 든 줄 5개에서 끝낸다. 쪽 번호는 「①지역」 줄이 있는 쪽이다.
        """
        first_line = self._lines[start]
        mark = _AREA_LINE.search(first_line.text)
        block_lines = [first_line.text[mark.start() :].lstrip()]
        text_line_count = 1
        for line in self._lines[start + 1 :]:
            if _is_block_end(line.text) or text_line_count == _MAX_TEXT_LINES:
                break
            text_line_count += bool(line.text.strip())
            block_lines.append(line.text)
        return ResidentBlock(first_line.page, "\n".join(block_lines).rstrip(), rule=1)

    def _find_region_table(self) -> ResidentBlock | None:
        """규칙 2: 「지역우선 공급기준」 제목 줄부터 20줄. 그 안에 %가 없으면 다음 제목을 본다."""
        for page_number, page in enumerate(self._pages, start=1):
            lines = page.split("\n")
            for index, line in enumerate(lines):
                if _TABLE_TITLE.search(line):
                    text = "\n".join(lines[index : index + _TABLE_LINES]).strip()
                    if "%" in text:
                        return ResidentBlock(page_number, text, rule=2)
        return None

    def _find_priority_sentence(self) -> ResidentBlock | None:
        """규칙 3: 첫 일반공급 절 제목 줄 아래에서 처음 나온 해당지역 우선 문장."""
        return next(self._iterate_priority_sentences(), None)

    def _iterate_priority_sentences(self) -> Iterator[ResidentBlock]:
        """「경쟁이 있을 경우 … 거주자가 우선」 문장이 시작하는 줄과 그 다음 줄을 차례로 준다.

        문장이 줄을 넘는 일이 있어 두 줄을 본다. 문장은 쪽 안에서만 찾는다.
        첫 일반공급 절 제목 줄 아래만 보고, 제목 줄이 없으면 아무것도 주지 않는다.
        """
        title = self.find_general_title()
        if title is None:
            return
        for page_number in range(title.page, len(self._pages) + 1):
            lines = self._pages[page_number - 1].split("\n")
            first_index = title.line if page_number == title.page else 0
            for index in range(first_index, len(lines)):
                text = "\n".join(lines[index : index + 2])
                if "경쟁이" in lines[index] and _SENTENCE.search(text):
                    yield ResidentBlock(page_number, text.strip(), rule=3)

    def _count_lines(self, pattern: re.Pattern[str]) -> int:
        return sum(bool(pattern.search(line.text)) for line in self._lines)


def _is_block_end(line: str) -> bool:
    """머리 기호가 줄 처음에 있거나, 표 칸 글자가 앞에 붙어 `■`가 줄 중간에 있거나, `②`가 있다."""
    return line.lstrip().startswith(_HEAD_MARKS) or "■" in line or "②" in line
