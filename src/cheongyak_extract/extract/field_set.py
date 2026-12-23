"""한 번에 묻는 필드 묶음과 그 프롬프트. 청약홈 표와 같은 필드 8개의 설명이 여기 있다."""

from dataclasses import dataclass

from cheongyak_extract.constants import FIELDS

_NULLABLE_STRING = {"anyOf": [{"type": "string"}, {"type": "null"}]}
_CELL_SCHEMA = {
    "type": "object",
    "properties": {
        "value": _NULLABLE_STRING,
        "evidence": _NULLABLE_STRING,
        "page": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
    },
    "required": ["value", "evidence", "page"],
    "additionalProperties": False,
}

_EIGHT_DESCRIPTIONS = {
    "공급위치": "'■ 공급위치' 줄의 소재지 전체(지번 주소, 단지·블록 이름). 괄호·기호도 글자 그대로",
    "공급규모": (
        "'■ 공급규모' 줄에서 이번에 분양하는 세대수 하나. "
        "'총 N세대 중 일반분양 M세대'면 M, '총 N세대'만 있으면 N. "
        "사전당첨자 취소분·특별공급 세부·동별 세대수는 고르지 않는다"
    ),
    "모집공고일": "입주자모집공고를 낸 날 하나(년.월.일). 접수·발표 일정의 날짜가 아니다",
    "당첨자 발표일": "당첨자 발표일 하나(년.월.일). 발표 방법·누리집 주소는 제외",
    "계약일": (
        "정당 계약 기간. 시작일~종료일 두 날짜 모두. "
        "끝 날짜에 연도가 없으면(월.일만 있으면) 시작 날짜의 연도를 붙여 쓴다"
        "(예: 원문이 '2030.05.07.(화) ~ 05.09.(목)'이면 "
        "value는 '2030.05.07.(화) ~ 2030.05.09.(목)'). "
        "예비입주자 등 다른 계약 일정이 아니다"
    ),
    "시행사": (
        "'사업주체 및 시공회사' 같은 표의 사업주체 칸 상호 하나. "
        "머리글이 시행수탁자(시행수탁사)와 시행위탁자(시행위탁사)로 나뉘어 있으면 "
        "시행수탁자 칸의 상호다('사업주체(시행수탁자)'도 시행수탁자 칸이다). "
        "머리글이 사업주체1·사업주체2면 사업주체1 칸의 상호다. "
        "머리글이 사업주체 하나뿐이면 그 칸의 상호이고, "
        "같은 공고에 신탁사가 따로 나와도 바꾸지 않는다. "
        "머리글 칸 순서와 상호 순서는 같다. 머리글에서 해당 칸이 몇 번째인지 센 뒤 "
        "상호 줄의 같은 번째 상호를 쓴다: 머리글이 '시행위탁자, 시행수탁자, 시공자'이고 "
        "상호가 'A, B, C'면 B, 머리글이 '시행수탁자, 시행위탁자, 시공사'이고 "
        "상호가 'A, B, C'면 A다. "
        "시공사·자금관리자·분양대금 납부계좌의 예금주·보증기관·분양대행사는 시행사가 아니다. "
        "상호는 하나다. 여러 상호를 잇지 않는다. 시행위탁자의 상호는 쓰지 않는다. "
        "상호 뒤에 붙은 사업명 같은 괄호 설명은 넣지 않는다"
    ),
    "시공사": (
        "사업주체 표의 시공사(시공자·시공업체) 칸 상호. 여럿이면 모두 ', '로 잇는다. "
        "시공사 머리글 뒤에 이름 없는 칸(Col4 등)이 이어지면 그 칸의 상호도 시공사다. "
        "머리글이 '사업주체, 시공사'이고 상호가 여러 개면 맨 앞 상호가 사업주체이고 "
        "나머지는 모두 시공사다. 사업주체와 시공사가 같은 회사면 둘 다 그 회사를 쓴다. "
        "사업자번호·법인번호는 넣지 않는다. "
        "사업주체·시행위탁자·분양대행사 칸의 회사는 넣지 않는다"
    ),
    "입주예정월": (
        "입주 예정 시기. 년·월까지만(일은 쓰지 않는다). "
        "연도가 두 자리('27)이면 네 자리(2027)로 쓴다"
    ),
}

_EIGHT_PROMPT_HEAD = """\
아래는 주택 입주자모집공고문 PDF 전체 텍스트다. 쪽마다 <page n> ... </page>로 감쌌다.
다음 8개 필드를 찾아 JSON으로 답한다.
필드마다 value(값), evidence(근거), page(근거가 있는 쪽 번호)를 쓴다.

- evidence는 value가 적힌 부분을 공고문 텍스트에서 글자 그대로 복사한 짧은 구절이다.
  한 줄이면 충분하고 길어도 연속된 두 줄이다. 줄바꿈과 띄어쓰기도 원문 그대로 둔다.
- 중간 줄을 건너뛰거나 여러 줄을 합쳐 쓰지 않는다. 길면 value 앞뒤 한 구절만 복사한다.
- value가 되는 숫자·날짜·이름이 evidence 안에 들어 있어야 한다.
  `구분`, `사업주체` 같은 표 머리글만 복사하지 않는다.
  값이 머리글과 떨어진 줄에 있으면 값이 있는 줄을 복사한다.
  날짜나 숫자만 복사하지 말고, 그 값이 무엇인지 알려 주는 라벨이 같은 줄에 있으면 함께 복사한다.
  표에서 한 줄에 칸이 여럿 늘어서 있으면 value가 있는 줄 하나를 줄 그대로 복사한다.
  원문에 없는 '■'·'•' 같은 기호를 앞에 붙이지 않는다.
  같은 문구가 여러 쪽에 있을 수 있으니 page는 복사한 줄이 실제로 들어 있는 <page n>으로 적는다.
- value는 evidence 안의 글자를 쓴다. 글자·괄호·기호를 빼거나 고치지 않는다.
  필드 정의가 시키는 연도를 보충하고 회사를 쉼표로 잇는 것만 허용한다.
  필드 정의에 맞게 필요한 부분만 고른다.
- 원문에 없는 문장을 만들어 쓰지 않는다. 복사할 수 없으면 value, evidence, page를 null로 둔다.
- page는 그 evidence가 들어 있는 <page n>의 n이다.
- 청약홈 공고 상세 표에 들어갈 값 하나를 value로 고른다.
- 공고문에 없거나 확실하지 않으면 value, evidence, page를 모두 null로 둔다. 추측하지 않는다.

필드:
"""


@dataclass(frozen=True)
class FieldSet:
    """LLM에 한 번에 묻는 필드 묶음.

    Attributes:
        names: 물을 필드 이름.
        descriptions: 필드 이름 -> 프롬프트에 넣을 설명.
        prompt_head: 프롬프트 맨 앞에 놓는 지시문.
    """

    names: tuple[str, ...]
    descriptions: dict[str, str]
    prompt_head: str

    @property
    def schema(self) -> dict:
        """structured outputs(strict)에 넘길 응답 모양. 필드 이름이 모두 필수 키다."""
        return {
            "type": "object",
            "properties": {name: _CELL_SCHEMA for name in self.names},
            "required": list(self.names),
            "additionalProperties": False,
        }

    def build_prompt(self, pages: list[str], only_page: int | None = None) -> str:
        """공고문 텍스트를 붙인 프롬프트를 만든다.

        Args:
            pages: 쪽 순서대로 놓은 공고문 텍스트.
            only_page: 주면 그 쪽(1부터)만 넣는다. 쪽 번호는 원래 번호를 그대로 쓴다.

        Returns:
            지시문, 필드 설명, 공고문 순서로 이은 프롬프트.
        """
        descriptions = "".join(f"- {name}: {self.descriptions[name]}\n" for name in self.names)
        numbers = [only_page] if only_page else range(1, len(pages) + 1)
        body = "".join(f"<page {number}>\n{pages[number - 1]}\n</page>\n" for number in numbers)
        return f"{self.prompt_head}{descriptions}\n공고문:\n{body}"


EIGHT_FIELDS = FieldSet(FIELDS, _EIGHT_DESCRIPTIONS, _EIGHT_PROMPT_HEAD)
