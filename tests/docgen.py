"""Deterministic DOCX, PPTX, HTML and Markdown test files, built from raw XML with the standard library.

They carry the same facts as tests/pdfgen.py (headings, sentences, the revenue table), so every
format is checked against one set of expectations.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from tests.pdfgen import HEADINGS, REPORT_TITLE, REVENUE_SENTENCE, TABLE, TABLE_LEAD_IN, TERMINATION_SENTENCE

CT = "http://schemas.openxmlformats.org/package/2006/content-types"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFDOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
CORE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title></cp:coreProperties>'
)


def _level(heading: str) -> int:
    return heading.split(" ", 1)[0].count(".") + 1


# ---------------------------------------------------------------- DOCX


def _p(text: str, style: str | None = None, page_break_before: bool = False) -> str:
    ppr = ""
    if style or page_break_before:
        ppr = "<w:pPr>"
        ppr += f'<w:pStyle w:val="{style}"/>' if style else ""
        ppr += "<w:pageBreakBefore/>" if page_break_before else ""
        ppr += "</w:pPr>"
    return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def _tbl(rows: list[list[str]]) -> str:
    out = "<w:tbl>"
    for r in rows:
        out += "<w:tr>" + "".join(f"<w:tc>{_p(c)}</w:tc>" for c in r) + "</w:tr>"
    return out + "</w:tbl>"


def make_docx(path: Path, *, title: str = REPORT_TITLE) -> Path:
    """Same structure as the PDF report: 1 Introduction, 1.1 Scope, 2 Results (+ table), 2.1 Revenue,
    3 Risks (on a new page, with the termination sentence)."""
    body = _p(title, "Title")
    body += _p(HEADINGS[0], "Heading1") + _p("This report covers the fiscal year 2025.")
    body += _p(HEADINGS[1], "Heading2") + _p("All business units are in scope.")
    body += _p(HEADINGS[2], "Heading1", page_break_before=True) + _p(TABLE_LEAD_IN) + _tbl(TABLE)
    body += _p(HEADINGS[3], "MyRevenueHeading") + _p(REVENUE_SENTENCE)
    body += _p(HEADINGS[4], "Heading1", page_break_before=True) + _p(TERMINATION_SENTENCE)
    document = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'
    styles = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{W}">'
        '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/></w:style>'
        # a custom style that inherits its heading level
        '<w:style w:type="paragraph" w:styleId="MyRevenueHeading"><w:name w:val="Revenue Heading"/>'
        '<w:basedOn w:val="Heading2"/></w:style>'
        "</w:styles>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{CT}">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{RELS}">'
            f'<Relationship Id="rId1" Type="{OFFDOC}/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", styles)
        z.writestr("docProps/core.xml", CORE.format(title=escape(title)))
    return path


# ---------------------------------------------------------------- PPTX


def _sp(text: str, ph: str | None, x: int, y: int) -> str:
    nvpr = f'<p:nvPr><p:ph type="{ph}"/></p:nvPr>' if ph else "<p:nvPr/>"
    paras = "".join(f"<a:p><a:r><a:t>{escape(t)}</a:t></a:r></a:p>" for t in text.split("\n"))
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="s"/><p:cNvSpPr/>{nvpr}</p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="6350000" cy="1270000"/></a:xfrm></p:spPr>'
        f"<p:txBody><a:bodyPr/>{paras}</p:txBody></p:sp>"
    )


def _frame(rows: list[list[str]]) -> str:
    trs = "".join(
        "<a:tr>"
        + "".join(
            f"<a:tc><a:txBody><a:p><a:r><a:t>{escape(c)}</a:t></a:r></a:p></a:txBody></a:tc>" for c in r
        )
        + "</a:tr>"
        for r in rows
    )
    return (
        '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="3" name="t"/><p:cNvGraphicFramePr/><p:nvPr/>'
        '</p:nvGraphicFramePr><p:xfrm><a:off x="1270000" y="2540000"/><a:ext cx="6350000" cy="2540000"/></p:xfrm>'
        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl>{trs}</a:tbl>'
        "</a:graphicData></a:graphic></p:graphicFrame>"
    )


SLIDES = [
    ("Quarterly review", [_sp("ACME Corp", "subTitle", 1270000, 2540000)], "Welcome everyone."),
    ("Revenue by region", [_sp(TABLE_LEAD_IN, None, 1270000, 1270000), _frame(TABLE)], ""),
    ("Contract terms", [_sp(TERMINATION_SENTENCE, "body", 1270000, 1270000)], "Legal reviewed this."),
]


def make_pptx(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{CT}">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        ids = "".join(f'<p:sldId id="{256 + n}" r:id="rId{n}"/>' for n in range(1, len(SLIDES) + 1))
        z.writestr(
            "ppt/presentation.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><p:presentation xmlns:p="{P}" xmlns:r="{OFFDOC}">'
            f"<p:sldIdLst>{ids}</p:sldIdLst></p:presentation>",
        )
        # listed out of order on purpose: slide order comes from sldIdLst, not from file names
        rels = "".join(
            f'<Relationship Id="rId{n}" Type="{OFFDOC}/slide" Target="slides/slide{n}.xml"/>'
            for n in reversed(range(1, len(SLIDES) + 1))
        )
        z.writestr(
            "ppt/_rels/presentation.xml.rels",
            f'<?xml version="1.0"?><Relationships xmlns="{RELS}">{rels}</Relationships>',
        )
        for n, (title, shapes, notes) in enumerate(SLIDES, start=1):
            tree = _sp(title, "title" if n > 1 else "ctrTitle", 635000, 317500) + "".join(shapes)
            z.writestr(
                f"ppt/slides/slide{n}.xml",
                f'<?xml version="1.0"?><p:sld xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{OFFDOC}">'
                f"<p:cSld><p:spTree>{tree}</p:spTree></p:cSld></p:sld>",
            )
            if notes:
                z.writestr(
                    f"ppt/slides/_rels/slide{n}.xml.rels",
                    f'<?xml version="1.0"?><Relationships xmlns="{RELS}">'
                    f'<Relationship Id="rId9" Type="{OFFDOC}/notesSlide" Target="../notesSlides/notesSlide{n}.xml"/>'
                    "</Relationships>",
                )
                z.writestr(
                    f"ppt/notesSlides/notesSlide{n}.xml",
                    f'<?xml version="1.0"?><p:notes xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
                    f"{_sp(notes, 'body', 0, 0)}</p:spTree></p:cSld></p:notes>",
                )
    return path


# ---------------------------------------------------------------- HTML and Markdown


def make_html(path: Path) -> Path:
    head = "".join(f"<th>{escape(c)}</th>" for c in TABLE[0])
    rows = "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in TABLE[1:])
    sections = ""
    for h in HEADINGS:
        n = _level(h)
        sections += f"<h{n}>{escape(h)}</h{n}>\n"
        if h == "2 Results":
            sections += f"<p>{escape(TABLE_LEAD_IN)}</p><table><caption>In thousands</caption><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"
        elif h == "2.1 Revenue":
            sections += f"<p>{escape(REVENUE_SENTENCE)}</p>"
        elif h == "3 Risks":
            sections += f"<div><p>{escape(TERMINATION_SENTENCE)}</p><ul><li>Notice in writing</li><li>Cure period</li></ul></div>"
        else:
            sections += "<p>This section describes the scope of the report.</p>"
    path.write_text(
        f"<!doctype html><html><head><title>{escape(REPORT_TITLE)}</title><style>p{{color:red}}</style>"
        f"<script>var hidden = 'never indexed';</script></head><body><nav>Home | About</nav>{sections}</body></html>",
        encoding="utf-8",
    )
    return path


def make_markdown(path: Path) -> Path:
    def row(cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    out = ["---", f"title: {REPORT_TITLE}", "---", ""]
    for h in HEADINGS:
        out += ["#" * _level(h) + " " + h, ""]
        if h == "2 Results":
            out += [TABLE_LEAD_IN, "", row(TABLE[0]), "|---|---:|---:|", *[row(r) for r in TABLE[1:]], ""]
        elif h == "2.1 Revenue":
            out += [f"**{REVENUE_SENTENCE}**", ""]
        elif h == "3 Risks":
            out += [TERMINATION_SENTENCE, "", "```", "# not a heading inside code", "```", ""]
        else:
            out += ["This section describes the scope of the [report](https://example.com).", ""]
    path.write_text("\n".join(out), encoding="utf-8")
    return path
