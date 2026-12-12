"""Shared assembly for formats that state their structure (DOCX, PPTX, HTML, Markdown).

These formats have no layout to infer: headings carry a level, tables carry cells. The builder turns
them into the same blocks the PDF parser produces, so outline, search, tables and citations work the
same way for every format. Formats without pages put everything on page 1; their boxes are zero.
"""

from __future__ import annotations

import re
from pathlib import Path

from .model import BBox, ParsedDoc, RawBlock
from .tables import to_markdown

NO_BOX: BBox = (0.0, 0.0, 0.0, 0.0)
_SPACE = re.compile(r"[ \t\u00a0]+")


def clean(text: str) -> str:
    lines = [_SPACE.sub(" ", ln).strip() for ln in text.replace("\r", "").split("\n")]
    return "\n".join(ln for ln in lines if ln)


class Builder:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.blocks: list[RawBlock] = []
        self.page = 1
        self.pages = 1
        self.title = ""

    def next_page(self, page: int | None = None) -> None:
        self.page = page if page is not None else self.page + 1
        self.pages = max(self.pages, self.page)

    def heading(self, text: str, level: int, bbox: BBox = NO_BOX) -> None:
        text = clean(text).replace("\n", " ")
        if not text:
            return
        level = max(1, min(level, 9))
        size = 24.0 - 2 * level  # larger for higher levels, as in a PDF
        self.blocks.append(RawBlock("heading", self.page, bbox, text, size=size, bold=True, level=level))

    def paragraph(self, text: str, bbox: BBox = NO_BOX) -> None:
        text = clean(text)
        if text:
            self.blocks.append(RawBlock("paragraph", self.page, bbox, text, size=10.0))

    def table(self, rows: list[list[str]], caption: str = "", bbox: BBox = NO_BOX) -> None:
        rows = [[clean(c).replace("\n", " ") for c in r] for r in rows]
        rows = [r for r in rows if any(r)]
        if not rows:
            return
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        if width == 1:  # a one-column "table" is a list in disguise
            self.paragraph("\n".join(r[0] for r in rows), bbox)
            return
        head, body = rows[0], rows[1:] or [[""] * width]
        label, header = head[0], head[1:]
        prev = self.blocks[-1] if self.blocks else None
        lead_in = prev.text if prev and prev.kind == "paragraph" and len(prev.text) <= 200 else ""
        self.blocks.append(
            RawBlock(
                "table",
                self.page,
                bbox,
                to_markdown(header, body, label),
                size=10.0,
                header=header,
                rows=body,
                caption=clean(caption).replace("\n", " "),
                lead_in=lead_in,
            )
        )

    def done(self, meta_title: str = "") -> ParsedDoc:
        if sum(len(b.text) for b in self.blocks) < 20:
            return ParsedDoc(self.path, self.path.stem, self.pages, status="no_text")
        first = next((b.text for b in self.blocks if b.kind == "heading"), "")
        title = clean(meta_title).replace("\n", " ") or self.title or first or self.path.stem
        return ParsedDoc(self.path, title, self.pages, blocks=self.blocks)
