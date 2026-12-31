from __future__ import annotations

import zipfile
from types import SimpleNamespace

import pytest

from pdfctx.library import Library
from pdfctx.outline import build_outline, section_path
from pdfctx.parse import SUPPORTED_SUFFIXES, parse_document
from pdfctx.parse.docling_backend import from_docling
from tests import docgen
from tests.pdfgen import HEADINGS, REPORT_TITLE, REVENUE_SENTENCE, TABLE, TABLE_LEAD_IN, TERMINATION_SENTENCE

MAKERS = {
    "docx": docgen.make_docx,
    "html": docgen.make_html,
    "md": docgen.make_markdown,
}


@pytest.fixture(params=sorted(MAKERS))
def report(request, tmp_path):
    return MAKERS[request.param](tmp_path / f"report.{request.param}")


def _table(doc):
    return next(b for b in doc.blocks if b.kind == "table")


def test_report_formats_keep_title_headings_levels_and_table(report):
    doc = parse_document(report)
    assert doc.status == "ok", doc.error
    assert doc.title == REPORT_TITLE
    sections, _ = build_outline(doc)
    titles = [s.title for s in sections]
    for h in HEADINGS:
        assert h in titles, (report.suffix, titles)
    by_title = {s.title: s for s in sections}
    assert section_path(sections, by_title["2.1 Revenue"].idx)[-2:] == ["2 Results", "2.1 Revenue"]
    assert section_path(sections, by_title["1.1 Scope"].idx)[-2:] == ["1 Introduction", "1.1 Scope"]
    table = _table(doc)
    assert table.header == TABLE[0][1:]
    assert table.rows == TABLE[1:]
    assert table.lead_in == TABLE_LEAD_IN
    texts = " ".join(b.text for b in doc.blocks)
    assert REVENUE_SENTENCE in texts and TERMINATION_SENTENCE in texts


def test_docx_pages_follow_page_breaks(tmp_path):
    doc = parse_document(docgen.make_docx(tmp_path / "r.docx"))
    page_of = {b.text: b.page for b in doc.blocks}
    assert page_of["1 Introduction"] == 1
    assert page_of["2 Results"] == 2
    assert page_of[TERMINATION_SENTENCE] == 3
    assert doc.pages == 3


def test_docx_keeps_nonbreaking_hyphens_in_text_and_table_cells(tmp_path):
    def label(left, right):
        return f"<w:p><w:r><w:t>{left}</w:t><w:noBreakHyphen/><w:t>{right}</w:t></w:r></w:p>"

    paragraph = label("See section A", "12.")
    header = f"<w:tr><w:tc>{docgen._p('Code')}</w:tc><w:tc>{docgen._p('Units')}</w:tc></w:tr>"
    row = f"<w:tr><w:tc>{label('AB', '123')}</w:tc><w:tc>{docgen._p('5')}</w:tc></w:tr>"
    table = f"<w:tbl>{header}{row}</w:tbl>"
    path = tmp_path / "codes.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{docgen.W}"><w:body>{paragraph}{table}</w:body></w:document>',
        )

    doc = parse_document(path)
    assert doc.blocks[0].text == "See section A\N{NON-BREAKING HYPHEN}12."
    assert _table(doc).rows == [["AB\N{NON-BREAKING HYPHEN}123", "5"]]


def test_docx_content_controls_keep_table_rows_and_cells_in_order(tmp_path):
    def control(content):
        return f"<w:sdt><w:sdtPr/><w:sdtContent>{content}</w:sdtContent></w:sdt>"

    def cell(value):
        return f"<w:tc>{docgen._p(value)}</w:tc>"

    header = f"<w:tr>{cell('Item')}{cell('Units')}{cell('Price')}</w:tr>"
    first = f"<w:tr>{cell('Pears')}{cell('2')}{cell('5')}</w:tr>"
    repeated = f"<w:tr>{cell('Apples')}{cell('4')}{cell('8')}</w:tr>"
    last = f"<w:tr>{cell('Lemons')}{control(cell('3'))}{cell('6')}</w:tr>"
    table = f"<w:tbl>{header}{first}{control(control(repeated))}{last}</w:tbl>"
    path = tmp_path / "form.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{docgen.W}"><w:body>{control(table)}</w:body></w:document>',
        )

    block = _table(parse_document(path))
    assert block.header == ["Units", "Price"]
    assert block.rows == [["Pears", "2", "5"], ["Apples", "4", "8"], ["Lemons", "3", "6"]]


def test_pptx_slides_are_pages_with_titles_boxes_tables_and_notes(tmp_path):
    doc = parse_document(docgen.make_pptx(tmp_path / "deck.pptx"))
    assert doc.status == "ok", doc.error
    assert doc.pages == 3
    heads = [(b.text, b.page) for b in doc.blocks if b.kind == "heading"]
    assert heads == [("Quarterly review", 1), ("Revenue by region", 2), ("Contract terms", 3)]
    table = _table(doc)
    assert table.page == 2 and table.rows == TABLE[1:]
    assert table.bbox == (100.0, 200.0, 600.0, 400.0)  # EMU → points
    term = next(b for b in doc.blocks if TERMINATION_SENTENCE in b.text)
    assert term.page == 3 and term.bbox == (100.0, 100.0, 600.0, 200.0)
    assert any(b.text == "Speaker notes: Legal reviewed this." and b.page == 3 for b in doc.blocks)


def test_html_skips_script_style_and_nav(tmp_path):
    doc = parse_document(docgen.make_html(tmp_path / "r.html"))
    texts = " ".join(b.text for b in doc.blocks)
    assert "never indexed" not in texts and "color:red" not in texts and "Home | About" not in texts
    assert "• Notice in writing" in texts
    assert _table(doc).caption == "In thousands"


def test_markdown_code_fences_are_not_headings(tmp_path):
    doc = parse_document(docgen.make_markdown(tmp_path / "r.md"))
    assert "# not a heading inside code" in " ".join(b.text for b in doc.blocks if b.kind == "paragraph")
    assert not any("not a heading" in b.text for b in doc.blocks if b.kind == "heading")
    assert any(b.text == REVENUE_SENTENCE for b in doc.blocks)  # emphasis markup dropped


def test_plain_text_is_paragraphs(tmp_path):
    p = tmp_path / "notes.txt"
    p.write_text("First paragraph about the termination notice period.\n\n# kept as text\nsecond line\n")
    doc = parse_document(p)
    assert [b.kind for b in doc.blocks] == ["paragraph", "paragraph"]
    assert doc.blocks[1].text == "# kept as text\nsecond line"


@pytest.mark.parametrize("suffix", [".docx", ".pptx"])
def test_broken_office_files_fail_cleanly(tmp_path, suffix):
    p = tmp_path / f"broken{suffix}"
    p.write_bytes(b"not a zip at all")
    assert parse_document(p).status == "failed"
    q = tmp_path / f"empty{suffix}"
    with zipfile.ZipFile(q, "w") as z:
        z.writestr("hello.txt", "hi")
    assert parse_document(q).status == "failed"


def test_password_protected_office_file_is_reported_encrypted(tmp_path):
    p = tmp_path / "secret.docx"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 504)
    assert parse_document(p).status == "encrypted"


def test_unknown_suffix_is_failed_not_raised(tmp_path):
    p = tmp_path / "x.xyz"
    p.write_text("hello")
    doc = parse_document(p)
    assert doc.status == "failed" and "unsupported" in doc.error


def test_library_indexes_mixed_folder_and_cites_each_format(tmp_path, report_pdf):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "report.pdf").write_bytes(report_pdf.read_bytes())
    docgen.make_docx(folder / "contract.docx")
    docgen.make_pptx(folder / "deck.pptx")
    docgen.make_html(folder / "page.html")
    docgen.make_markdown(folder / "notes.md")
    (folder / "~$contract.docx").write_bytes(b"owner lock file")  # Word's lock file: ignored
    (folder / "image.png").write_bytes(b"\x89PNG")  # unsupported: ignored
    lib = Library(tmp_path / "i.db", roots=[folder])
    docs = {d["file"].rsplit("/", 1)[-1]: d for d in lib.list_documents()["documents"]}
    assert set(docs) == {"report.pdf", "contract.docx", "deck.pptx", "page.html", "notes.md"}
    assert all(d["status"] == "ok" for d in docs.values()), docs
    hits = lib.search("termination notice period", k=20)["results"]
    best: dict[str, dict] = {}
    for h in hits:  # ranked best first
        best.setdefault(h["doc_id"], h)
    assert len(best) == 5  # every format answers
    for h in best.values():
        assert TERMINATION_SENTENCE in lib.cite(h["block_id"])["text"], h


def test_every_supported_suffix_has_a_parser():
    assert {".pdf", ".docx", ".pptx", ".html", ".htm", ".md", ".markdown", ".txt"} <= SUPPORTED_SUFFIXES


def test_docling_documents_map_to_blocks_with_pages_and_top_left_boxes(tmp_path):
    class Box:
        def __init__(self, left, top, right, bottom):
            self.l, self.t, self.r, self.b = left, top, right, bottom

        def to_top_left_origin(self, page_height):
            return Box(self.l, page_height - self.t, self.r, page_height - self.b)

    def item(label, text="", page=1, box=(0, 700, 100, 680), **kw):
        prov = SimpleNamespace(page_no=page, bbox=Box(*box))
        return SimpleNamespace(label=f"DocItemLabel.{label.upper()}", text=text, prov=[prov], **kw)

    cell = lambda t: SimpleNamespace(text=t)  # noqa: E731
    grid = [[cell(c) for c in r] for r in TABLE]
    items = [
        item("page_header", "ACME confidential"),
        item("title", REPORT_TITLE),
        item("section_header", "2 Results", level=1),
        item("text", TABLE_LEAD_IN),
        item("table", page=2, data=SimpleNamespace(grid=grid), caption_text=lambda doc: "In thousands"),
        item("section_header", "3 Risks", page=3, level=1),
        item("text", TERMINATION_SENTENCE, page=3, box=(72, 500, 300, 480)),
    ]
    page = SimpleNamespace(size=SimpleNamespace(height=792.0))
    doc = SimpleNamespace(pages={1: page, 2: page, 3: page}, iterate_items=lambda: [(i, 0) for i in items])
    parsed = from_docling(doc, tmp_path / "x.pdf")
    assert parsed.status == "ok" and parsed.pages == 3
    assert "ACME confidential" not in " ".join(b.text for b in parsed.blocks)
    table = _table(parsed)
    assert table.page == 2 and table.rows == TABLE[1:] and table.caption == "In thousands"
    term = next(b for b in parsed.blocks if b.text == TERMINATION_SENTENCE)
    assert term.page == 3 and term.bbox == (72.0, 292.0, 300.0, 312.0)
    sections, _ = build_outline(parsed)
    assert [(s.title, s.level) for s in sections] == [(REPORT_TITLE, 1), ("2 Results", 2), ("3 Risks", 2)]


def test_unpaged_formats_return_several_results_per_document(tmp_path):
    md = tmp_path / "policy.md"
    md.write_text(
        "# Policy\n\n## Travel\n\nThe notice period for travel requests is ten days.\n\n"
        "## Leave\n\nThe notice period for annual leave is thirty days.\n\n"
        "## Exit\n\nThe notice period for resignations is sixty days.\n"
    )
    lib = Library(tmp_path / "i.db", roots=[md])
    hits = lib.search("notice period", k=5)["results"]
    assert (
        len({h["block_id"] for h in hits if h["kind"] == "paragraph"}) == 3
    )  # one per section, not one per file
