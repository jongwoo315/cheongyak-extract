import hashlib
import json
from pathlib import Path

import pytest

from cheongyak_extract.constants import FIELDS
from cheongyak_extract.extract import field_extractor as ex
from cheongyak_extract.extract.field_extractor import FieldExtractor
from cheongyak_extract.extract.field_set import EIGHT_FIELDS, FieldSet
from cheongyak_extract.extract.grounding import is_grounded
from cheongyak_extract.models import Extraction


def test_fields_are_the_eight_single_cell_values():
    assert FIELDS == (
        "공급위치",
        "공급규모",
        "모집공고일",
        "당첨자 발표일",
        "계약일",
        "시행사",
        "시공사",
        "입주예정월",
    )


def test_extraction_accepts_empty_and_filled_forms():
    assert Extraction(None, None, None).value is None
    assert Extraction("358세대", "일반분양 358세대", 7).page == 7


@pytest.mark.parametrize(
    "args",
    [
        (None, "근거", None),  # 값 없음 + 근거
        (None, None, 3),  # 값 없음 + 쪽
        ("", "근거", 1),  # 빈 문자열도 값 없음
        ("  ", None, 1),
        ("값", None, 1),  # 값 있음 + 근거 없음
        ("값", "  ", 1),
        ("값", "근거", None),  # 값 있음 + 쪽 없음
        ("값", "근거", 0),  # 쪽 < 1
        ("값", "근거", -2),
    ],
)
def test_extraction_rejects_contradictions(args):
    with pytest.raises(ValueError):
        Extraction(*args)


def test_grounded_ignores_all_whitespace_on_both_sides():
    page = "계약일 2026.11.23 ~ 2026.11.29\n입주"
    assert is_grounded("2026.11.23~\n2026.11.29", page)  # 줄이 끊긴 근거, 공백이 있는 쪽
    assert is_grounded("계약일\u00a02026.11.23 ~ 2026.11.29", page)


def test_grounded_is_false_when_text_differs_or_evidence_is_empty():
    assert not is_grounded("2026.11.30", "2026.11.29")
    assert not is_grounded("", "아무 텍스트")
    assert not is_grounded(None, "아무 텍스트")
    assert not is_grounded("   ", "아무 텍스트")


PAGES = ["입주자모집공고 모집공고일 2026.10.23", "계약일 2026.11.23 ~\n2026.11.25 일반분양 358세대"]


def cell(value, evidence, page):
    return {"value": value, "evidence": evidence, "page": page}


def respond(**cells):
    """FIELDS 전부 null인 응답에 cells(필드 이름의 공백은 _)를 덮어쓴다."""
    body = {f: cell(None, None, None) for f in FIELDS}
    body.update({k.replace("_", " "): v for k, v in cells.items()})
    return json.dumps(body, ensure_ascii=False)


def run(response: str, pages=PAGES):
    # 규칙 1~5의 기본 동작은 A안 기준
    return FieldExtractor(lambda prompt: response).extract(pages, rule="A")


def test_prompt_marks_every_page_and_names_every_field():
    prompt = EIGHT_FIELDS.build_prompt(PAGES)
    assert "<page 1>" in prompt and "<page 2>" in prompt
    assert PAGES[1] in prompt
    assert all(f in prompt for f in FIELDS)


def test_output_schema_requires_all_eight_keys_strictly():
    schema = EIGHT_FIELDS.schema
    assert tuple(schema["properties"]) == FIELDS
    assert schema["required"] == list(FIELDS)
    assert schema["additionalProperties"] is False
    for sub in schema["properties"].values():
        assert sub["additionalProperties"] is False
        assert sub["required"] == ["value", "evidence", "page"]


def test_extract_asks_once_and_returns_every_field():
    calls = []

    def ask(prompt):
        calls.append(prompt)
        return respond(계약일=cell("2026.11.23 ~ 2026.11.25", "2026.11.23 ~ 2026.11.25", 2))

    out = FieldExtractor(ask).extract(PAGES)
    assert len(calls) == 1 and calls[0] == EIGHT_FIELDS.build_prompt(PAGES)
    assert tuple(out.fields) == FIELDS
    assert out.fields["계약일"] == Extraction(
        "2026.11.23 ~ 2026.11.25", "2026.11.23 ~ 2026.11.25", 2
    )
    assert out.fields["시행사"] == Extraction(None, None, None)
    assert out.blank_reasons["시행사"] == ex.NO_VALUE
    assert "계약일" not in out.blank_reasons


def test_rule_5_missing_key_is_blank_not_keyerror():
    body = json.loads(respond())
    del body["시공사"]
    out = run(json.dumps(body, ensure_ascii=False))
    assert tuple(out.fields) == FIELDS
    assert out.fields["시공사"] == Extraction(None, None, None)
    assert out.blank_reasons["시공사"] == ex.NO_KEY


def test_rule_1_empty_value_is_blank_even_with_evidence():
    out = run(respond(시행사=cell("  ", "계약일", 1)))
    assert out.fields["시행사"] == Extraction(None, None, None)
    assert out.blank_reasons["시행사"] == ex.NO_VALUE


@pytest.mark.parametrize("evidence,page", [(None, 1), ("  ", 1), ("계약일", None)])
def test_rule_2_missing_evidence_or_page_is_blank(evidence, page):
    out = run(respond(계약일=cell("2026.11.23", evidence, page)))
    assert out.fields["계약일"] == Extraction(None, None, None)
    assert out.blank_reasons["계약일"] == ex.NO_EVIDENCE


@pytest.mark.parametrize("page", [0, 3, -1])
def test_rule_3_page_outside_range_is_blank(page):
    out = run(respond(계약일=cell("2026.11.23", "계약일", page)))
    assert out.fields["계약일"] == Extraction(None, None, None)
    assert out.blank_reasons["계약일"] == ex.BAD_PAGE


def test_rule_4_evidence_not_on_that_page_is_blank():
    # 근거는 2쪽에 있는데 1쪽이라고 적었다
    out = run(respond(계약일=cell("2026.11.23", "계약일 2026.11.23", 1)))
    assert out.fields["계약일"] == Extraction(None, None, None)
    assert out.blank_reasons["계약일"] == ex.NOT_IN_PAGE
    # 어느 쪽에도 없는 문장
    out = run(respond(계약일=cell("2026.12.01", "계약일 2026.12.01", 2)))
    assert out.blank_reasons["계약일"] == ex.NOT_IN_PAGE


def test_rule_4_matches_across_line_breaks():
    out = run(respond(계약일=cell("2026.11.23 ~ 2026.11.25", "2026.11.23 ~ 2026.11.25", 2)))
    assert out.fields["계약일"].page == 2


def test_value_need_not_appear_inside_evidence():
    out = run(respond(공급규모=cell("358세대", "일반분양 358세대", 2)))
    assert out.fields["공급규모"] == Extraction("358세대", "일반분양 358세대", 2)


@pytest.mark.parametrize("response", ["not json", "", "[1, 2]", "null", '{"공급위치": '])
def test_non_json_or_non_object_blanks_everything_with_reason(response):
    out = run(response)
    assert tuple(out.fields) == FIELDS
    assert all(v == Extraction(None, None, None) for v in out.fields.values())
    assert set(out.blank_reasons) == set(FIELDS)
    assert set(out.blank_reasons.values()) == {ex.BAD_JSON}


@pytest.mark.parametrize(
    "bad",
    ["문자열", None, [1], cell(5, "계약일", 1), cell("v", 7, 1), cell("v", "계약일", "1")],
)
def test_malformed_cell_is_blank_and_does_not_crash(bad):
    out = run(respond(계약일=bad))
    assert out.fields["계약일"] == Extraction(None, None, None)
    assert "계약일" in out.blank_reasons


def test_error_raised_by_ask_is_not_swallowed_as_bad_json():
    def ask(prompt: str) -> str:
        raise json.JSONDecodeError("캐시가 깨짐", "{", 1)

    with pytest.raises(json.JSONDecodeError):
        FieldExtractor(ask).extract(["p"])


# --- 값을 남기는 조건 A·B·C안 (설계 §값을 남기는 조건) ---

RULE_PAGES = ["구분\n사업주체 (주)가나건설\n시공사 (주)다라건설", "일반분양 358세대 공급"]


def run_rule(rule, **cells):
    return FieldExtractor(lambda prompt: respond(**cells)).extract(RULE_PAGES, rule=rule)


def test_rules_are_a_b_c_and_the_default_is_one_of_them():
    assert ex.RULES == ("A", "B", "C")
    assert ex.DEFAULT_RULE in ex.RULES
    # 근거는 쪽에 없고 값만 있는 응답: 기본 안이 어느 쪽 동작인지 고정한다(C안이면 남긴다)
    only_value = respond(공급규모=cell("358세대", "엉뚱한 근거", 2))
    extractor = FieldExtractor(lambda p: only_value)
    default = extractor.extract(RULE_PAGES)
    assert default == extractor.extract(RULE_PAGES, ex.DEFAULT_RULE)
    assert default.fields["공급규모"].value == "358세대"


def test_unknown_rule_is_a_value_error():
    with pytest.raises(ValueError):
        FieldExtractor(lambda p: respond()).extract(RULE_PAGES, rule="D")


@pytest.mark.parametrize("rule", ex.RULES)
def test_every_rule_keeps_a_value_that_is_inside_an_evidence_that_is_on_the_page(rule):
    out = run_rule(rule, 공급규모=cell("358세대", "일반분양 358\n세대", 2))
    assert out.fields["공급규모"].value == "358세대"
    assert "공급규모" not in out.blank_reasons


def test_rule_a_keeps_a_value_that_is_not_in_its_evidence_but_b_blanks_it():
    # 표 머리글만 근거로 준 값(첫 시도 리뷰 지적 3): 근거는 그 쪽에 있고 값은 근거 안에 없다
    cells = {"시행사": cell("(주)가나건설", "구분", 1)}
    assert run_rule("A", **cells).fields["시행사"].value == "(주)가나건설"
    assert run_rule("C", **cells).fields["시행사"].value == "(주)가나건설"
    b = run_rule("B", **cells)
    assert b.fields["시행사"] == Extraction(None, None, None)
    assert b.blank_reasons["시행사"] == ex.VALUE_NOT_IN_EVIDENCE


def test_rule_c_keeps_a_value_on_the_page_when_its_evidence_is_not_but_a_and_b_blank_it():
    cells = {"시공사": cell("(주)다라건설", "시공사는 (주)다라건설이다", 1)}
    for rule in ("A", "B"):
        out = run_rule(rule, **cells)
        assert out.fields["시공사"].value is None
        assert out.blank_reasons["시공사"] == ex.NOT_IN_PAGE
    c = run_rule("C", **cells)
    assert c.fields["시공사"] == Extraction("(주)다라건설", "시공사는 (주)다라건설이다", 1)
    assert "시공사" not in c.blank_reasons


def test_rule_c_compares_the_value_with_the_page_ignoring_whitespace():
    c = run_rule("C", 공급규모=cell("358 세대", "엉뚱한 근거", 2))
    assert c.fields["공급규모"].value == "358 세대"


def test_rule_c_blanks_when_neither_evidence_nor_value_is_on_the_page():
    c = run_rule("C", 공급규모=cell("999세대", "일반분양 999세대", 2))
    assert c.fields["공급규모"].value is None
    assert c.blank_reasons["공급규모"] == ex.NEITHER_IN_PAGE


def test_rule_c_looks_for_the_value_only_on_the_page_the_response_names():
    # 358세대는 2쪽에만 있다. 1쪽이라고 적은 응답은 근거도 값도 그 쪽에 없으므로 비운다
    c = run_rule("C", 공급규모=cell("358세대", "엉뚱한 근거", 1))
    assert c.fields["공급규모"].value is None
    assert c.blank_reasons["공급규모"] == ex.NEITHER_IN_PAGE


@pytest.mark.parametrize("rule", ex.RULES)
def test_structural_rules_apply_to_every_rule(rule):
    out = run_rule(
        rule, 공급규모=cell("358세대", "일반분양 358세대", 9), 시행사=cell("가", "가", None)
    )
    assert out.blank_reasons["공급규모"] == ex.BAD_PAGE
    assert out.blank_reasons["시행사"] == ex.NO_EVIDENCE


def test_extract_rules_asks_once_and_returns_one_result_per_rule():
    calls = []
    body = respond(시행사=cell("(주)가나건설", "구분", 1))

    def ask(prompt):
        calls.append(prompt)
        return body

    out = FieldExtractor(ask).extract_by_rule(RULE_PAGES)
    assert len(calls) == 1
    assert tuple(out) == ex.RULES
    assert out["A"].fields["시행사"].value == "(주)가나건설"
    assert out["B"].fields["시행사"].value is None


# --- 프롬프트가 값의 꼴과 시행사 정의를 정한다 (#147 세 번째 시도) ---


def test_prompt_adds_a_missing_year_but_otherwise_keeps_dates_as_written():
    # 날짜를 ISO로 바꿔 쓰게 하면 값이 쪽에 없어 C안이 근거 어긋난 칸을 못 살린다(수정 1 실측)
    prompt = EIGHT_FIELDS.build_prompt(PAGES)
    assert "끝 날짜에 연도가 없으면" in prompt and "시작 날짜의 연도를 붙여" in prompt
    assert "두 자리" in prompt and "네 자리" in prompt
    assert "YYYY-MM-DD" not in prompt
    assert "사업자번호" in prompt and "법인번호" in prompt


def test_prompt_defines_the_developer_by_the_notice_table_header_not_by_trust_company():
    prompt = EIGHT_FIELDS.build_prompt(PAGES)
    developer = prompt.split("- 시행사:")[1].split("\n- ")[0]
    assert "시행수탁자" in developer and "사업주체1" in developer
    assert "몇 번째" in developer  # 머리글 칸 순서와 상호 순서는 같다
    assert "자금관리자" in developer and "납부계좌" in developer
    assert "신탁 방식이면 신탁사" not in developer  # 두 번째 시도의 정의


def test_prompt_does_not_name_a_notice_or_a_company():
    import re

    prompt = EIGHT_FIELDS.build_prompt(PAGES)
    assert not re.search(r"2026\d{6}", prompt)
    for name in ("하나자산신탁", "케이비부동산신탁", "옥포드림", "서광건영", "에이치엠서빈"):
        assert name not in prompt


def test_value_copy_rule_names_the_only_changes_it_allows():
    assert "연도를 보충하고 회사를 쉼표로 잇는 것" in EIGHT_FIELDS.build_prompt(PAGES)


def test_prompt_keeps_the_developer_to_one_company_and_the_builder_to_the_columns_after_it():
    prompt = EIGHT_FIELDS.build_prompt(PAGES)
    developer = prompt.split("- 시행사:")[1].split("\n- ")[0]
    builder = prompt.split("- 시공사:")[1].split("\n- ")[0]
    assert "여러 상호를 잇지 않는다" in developer and "시행위탁자의 상호는 쓰지 않는다" in developer
    assert "이름 없는 칸" in builder and "나머지는 모두 시공사" in builder
    assert "같은 회사면 둘 다" in builder
    assert "월.일만 있으면" in prompt


TWO = FieldSet(
    ("가필드", "나필드"),
    {"가필드": "가 설명", "나필드": "나 설명"},
    "다음 2개 필드를 찾는다.\n필드:\n",
)


def test_default_field_set_is_the_eight_fields_and_changes_neither_prompt_nor_schema():
    assert EIGHT_FIELDS.names == FIELDS
    assert FieldExtractor(lambda prompt: "").field_set is EIGHT_FIELDS
    recorded = (Path(__file__).parent / "fixtures/llm/prompt.sha256").read_text().strip()
    assert hashlib.sha256(EIGHT_FIELDS.build_prompt([]).encode()).hexdigest() == recorded
    assert EIGHT_FIELDS.build_prompt(PAGES).startswith(EIGHT_FIELDS.prompt_head)


def test_another_field_set_puts_only_its_fields_in_prompt_and_schema():
    prompt = TWO.build_prompt(PAGES)
    assert prompt.startswith(TWO.prompt_head)
    assert "- 가필드: 가 설명\n- 나필드: 나 설명\n" in prompt
    assert "공급위치" not in prompt
    assert tuple(TWO.schema["properties"]) == TWO.names
    assert TWO.schema["required"] == list(TWO.names)
    assert TWO.schema["additionalProperties"] is False


def test_extract_reads_only_the_keys_of_the_given_field_set():
    body = {"가필드": cell("358세대", "일반분양 358세대", 2), "나필드": cell(None, None, None)}
    out = FieldExtractor(lambda p: json.dumps(body, ensure_ascii=False), TWO).extract(PAGES)
    assert tuple(out.fields) == TWO.names
    assert out.fields["가필드"].value == "358세대"
    assert out.blank_reasons == {"나필드": ex.NO_VALUE}


def test_extract_with_another_field_set_reports_a_missing_key_and_bad_json():
    out = FieldExtractor(lambda p: json.dumps({"가필드": cell(None, None, None)}), TWO).extract(
        PAGES
    )
    assert out.blank_reasons["나필드"] == ex.NO_KEY
    bad = FieldExtractor(lambda p: "[]", TWO).extract_by_rule(PAGES)["C"]
    assert tuple(bad.fields) == TWO.names and set(bad.blank_reasons.values()) == {ex.BAD_JSON}


def test_only_puts_just_that_page_in_the_prompt_with_its_real_page_number():
    prompt = TWO.build_prompt(PAGES, only_page=2)
    assert f"<page 2>\n{PAGES[1]}\n</page>\n" in prompt
    assert "<page 1>" not in prompt and prompt.count("<page ") == 1
    assert TWO.build_prompt(PAGES, only_page=None) == TWO.build_prompt(PAGES)


def test_extract_with_only_asks_one_page_and_still_checks_the_evidence_on_that_page():
    asked = []
    body = {"가필드": cell("358세대", "일반분양 358세대", 2), "나필드": cell(None, None, None)}

    def ask(prompt):
        asked.append(prompt)
        return json.dumps(body, ensure_ascii=False)

    out = FieldExtractor(ask, TWO).extract(PAGES, only_page=2)
    assert asked == [TWO.build_prompt(PAGES, only_page=2)]
    assert out.fields["가필드"].page == 2
