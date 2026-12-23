import pymupdf

from cheongyak_extract.pdf_text import read_pages


def make_pdf(path, texts):
    doc = pymupdf.open()
    for t in texts:
        doc.new_page().insert_text((72, 72), t)
    doc.save(path)
    doc.close()


def test_pages_returns_one_text_per_page(tmp_path):
    pdf = tmp_path / "notice.pdf"
    make_pdf(pdf, ["first page", "second page"])
    out = read_pages(pdf)
    assert len(out) == 2
    assert "first page" in out[0] and "second page" in out[1]


def test_pages_sorts_by_reading_order_by_default(tmp_path):
    # 아래 줄을 먼저 그린 PDF: 기본 순서는 그린 순서, sort=True는 위에서 아래로 읽는 순서
    pdf = tmp_path / "notice.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 200), "lower line")
    page.insert_text((72, 72), "upper line")
    doc.save(pdf)
    doc.close()
    assert read_pages(pdf)[0].index("upper") < read_pages(pdf)[0].index("lower")
    assert read_pages(pdf, sort=False)[0].index("lower") < read_pages(pdf, sort=False)[0].index(
        "upper"
    )


def make_table_pdf(path, rows):
    """1쪽에 본문 한 줄과 선으로 그린 표 하나, 2쪽에는 표 없이 문장 한 줄."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "본문 문장", fontname="korea")
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            rect = pymupdf.Rect(72 + c * 120, 100 + r * 30, 72 + (c + 1) * 120, 130 + r * 30)
            page.draw_rect(rect, width=0.8)
            page.insert_text((rect.x0 + 4, rect.y0 + 20), text, fontname="korea")
    doc.new_page().insert_text((72, 72), "표 없는 쪽", fontname="korea")
    doc.save(path)
    doc.close()


TABLE = [["구 분", "시행수탁자", "시공사"], ["상 호", "하나자산신탁", "아이파크현대산업개발"]]


def test_tables_true_appends_markdown_of_that_pages_table_after_the_text(tmp_path):
    pdf = tmp_path / "notice.pdf"
    make_table_pdf(pdf, TABLE)
    t0, t1 = read_pages(pdf), read_pages(pdf, tables=True)
    assert t1[0].startswith(t0[0])  # T0 텍스트를 지우지 않는다
    assert "|구 분|시행수탁자|시공사|" in t1[0]
    assert "|상 호|하나자산신탁|아이파크현대산업개발|" in t1[0]  # 머리글과 값이 같은 열에 있다
    assert "|구 분|" not in t0[0]


def test_tables_true_leaves_a_page_without_a_table_as_it_was(tmp_path):
    pdf = tmp_path / "notice.pdf"
    make_table_pdf(pdf, TABLE)
    assert read_pages(pdf, tables=True)[1] == read_pages(pdf)[1]


def test_tables_default_is_off():
    import inspect

    assert inspect.signature(read_pages).parameters["tables"].default is False


def test_has_text_is_false_for_a_pdf_with_only_blank_pages_and_true_otherwise(tmp_path):
    from cheongyak_extract.pdf_text import has_text

    blank, full = tmp_path / "blank.pdf", tmp_path / "full.pdf"
    make_pdf(blank, ["", ""])
    make_pdf(full, ["", "공고문"])
    assert has_text(full) and not has_text(blank)


def make_rotated_pdf(path):
    """글자를 90도 돌려 그린 쪽에 쪽 회전 90을 걸어 가로로 읽히게 한 PDF(2026000184 꼴)."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((100, 700), "2순위 : ①지역 → ②추첨", fontname="korea", rotate=90)
    page.insert_text((130, 700), "해당지역 거주자 우선", fontname="korea", rotate=90)
    page.set_rotation(90)
    doc.save(path)
    doc.close()


def test_pages_reads_a_rotated_page_in_reading_order(tmp_path):
    # 회전을 안 풀면 get_text(sort=True)가 글자를 세로로 훑어 줄이 뒤섞인다
    pdf = tmp_path / "notice.pdf"
    make_rotated_pdf(pdf)
    lines = read_pages(pdf)[0].split("\n")
    assert lines[0] == "2순위 : ①지역 → ②추첨"
    assert "해당지역 거주자 우선" in lines


def test_pages_leaves_an_unrotated_page_as_it_was(tmp_path):
    pdf = tmp_path / "notice.pdf"
    make_pdf(pdf, ["first page"])
    with pymupdf.open(pdf) as doc:
        assert read_pages(pdf)[0] == doc[0].get_text(sort=True)
