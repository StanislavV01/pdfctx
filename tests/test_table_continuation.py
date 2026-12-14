"""A table that runs onto the next page keeps its column header there."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdfctx.parse.blocks import carry_table_headers
from pdfctx.parse.model import RawBlock
from pdfctx.parse.pdf import parse_pdf

W, H = letter
YEARS = ["2018", "2017", "2016"]
PAGE1_ROWS = [
    ["Net income", "5,363", "4,869", "5,058"],
    ["Depreciation and amortization", "1,488", "1,544", "1,474"],
    ["Net cash from operating activities", "6,439", "6,240", "6,662"],
]
PAGE2_ROWS = [
    ["Purchases of property, plant and equipment", "(1,577)", "(1,373)", "(1,420)"],
    ["Acquisitions, net of cash acquired", "13", "(2,023)", "(16)"],
    ["Net cash used in investing activities", "(222)", "(3,086)", "(1,403)"],
]


def _row(c: canvas.Canvas, y: float, cells: list[str]) -> None:
    c.drawString(72, y, cells[0])
    for n, v in enumerate(cells[1:]):
        c.drawRightString(400 + 70 * n, y, v)


def _filler(c: canvas.Canvas, y: float, lines: int) -> float:
    for _ in range(lines):
        c.drawString(72, y, "The company reviewed its cash flows and the outlook for the coming fiscal year.")
        y -= 14
    return y


def make_pdf(path: Path, *, heading_on_page2: bool = False) -> Path:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 72, "Consolidated Statement of Cash Flows")
    c.setFont("Helvetica", 10)
    y = _filler(c, H - 110, 30)
    y -= 20
    for n, year in enumerate(YEARS):
        c.drawRightString(400 + 70 * n, y, year)
    for cells in PAGE1_ROWS:
        y -= 16
        _row(c, y, cells)
    c.showPage()
    c.setFont("Helvetica", 10)
    y = H - 72
    if heading_on_page2:
        c.setFont("Helvetica-Bold", 16)
        c.drawString(72, y, "Segment Information")
        c.setFont("Helvetica", 10)
        y -= 30
    for cells in PAGE2_ROWS:
        _row(c, y, cells)
        y -= 16
    _filler(c, y - 30, 10)
    c.showPage()
    c.save()
    return path


def _tables(doc) -> dict[int, list[RawBlock]]:
    out: dict[int, list[RawBlock]] = {}
    for b in doc.blocks:
        if b.kind == "table":
            out.setdefault(b.page, []).append(b)
    return out


def test_continuation_page_inherits_header(tmp_path):
    doc = parse_pdf(make_pdf(tmp_path / "cf.pdf"))
    tables = _tables(doc)
    assert tables[1][-1].header == YEARS
    cont = next(t for t in tables[2] if any(r[0].startswith("Purchases of property") for r in t.rows))
    assert cont.header == YEARS
    assert "2018" in cont.text and "(1,577)" in cont.text


def test_no_carry_when_a_heading_starts_the_page(tmp_path):
    doc = parse_pdf(make_pdf(tmp_path / "cf.pdf", heading_on_page2=True))
    cont = next(t for t in _tables(doc)[2] if any(r[0].startswith("Purchases of property") for r in t.rows))
    assert not any(h.strip() for h in cont.header)


def _table(page: int, header: list[str], rows: int = 2, width: int = 3) -> RawBlock:
    return RawBlock(
        "table",
        page,
        (0, 0, 1, 1),
        "",
        header=header,
        rows=[[f"row {page}.{n}", *["1"] * width] for n in range(rows)],
    )


def test_unit_rules():
    head = ["2018", "2017", "2016"]
    blank = ["", "", ""]
    # carried, and carried again onto a third page
    blocks = [_table(1, head), _table(2, list(blank)), _table(3, list(blank))]
    assert carry_table_headers(blocks) == 2
    assert blocks[2].header == head
    # different column count: not carried
    blocks = [_table(1, head), _table(2, ["", ""], width=2)]
    assert carry_table_headers(blocks) == 0
    # a gap page in between: not carried
    blocks = [_table(1, head), _table(3, list(blank))]
    assert carry_table_headers(blocks) == 0
    # a heading after the first table on the previous page: not carried
    blocks = [_table(1, head), RawBlock("heading", 1, (0, 0, 1, 1), "Notes"), _table(2, list(blank))]
    assert carry_table_headers(blocks) == 0
    # not the first table on its page: not carried
    blocks = [_table(1, head), _table(2, ["a", "b", "c"]), _table(2, list(blank))]
    assert carry_table_headers(blocks) == 0
    # a table that has its own header keeps it
    blocks = [_table(1, head), _table(2, ["Q1", "Q2", "Q3"])]
    assert carry_table_headers(blocks) == 0
    assert blocks[1].header == ["Q1", "Q2", "Q3"]


def test_caption_rules():
    head = ["2018", "2017", "2016"]
    for caption, carried in [("", 1), ("Cash flows (continued)", 1), ("cash  FLOWS", 1), ("Segment data", 0)]:
        first = _table(1, head)
        first.caption = "Cash flows"
        cont = _table(2, ["", "", ""])
        cont.caption = caption
        assert carry_table_headers([first, cont]) == carried, caption
