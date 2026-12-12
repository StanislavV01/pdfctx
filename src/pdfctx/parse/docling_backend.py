"""Optional Docling backend for PDFs (`pip install "pdfctx[docling]"`, then PDFCTX_PARSER=docling).

Docling (IBM, MIT) runs layout and table models, so it reads scans, charts and unusual layouts that
the built-in text-layer parser cannot. It is much slower and needs a few GB of models, which is why it
is opt-in. Its output is mapped onto the same blocks, with pages and boxes, so everything downstream
(outline, table rows, citations) works unchanged.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .build import Builder
from .model import BBox, ParsedDoc

_converter = None


def wanted() -> bool:
    return os.environ.get("PDFCTX_PARSER", "").strip().lower() == "docling"


def _box(item: Any, doc: Any) -> tuple[int, BBox]:
    prov = (getattr(item, "prov", None) or [None])[0]
    if prov is None:
        return 1, (0.0, 0.0, 0.0, 0.0)
    page_no = int(getattr(prov, "page_no", 1) or 1)
    bbox = prov.bbox
    page = (getattr(doc, "pages", None) or {}).get(page_no)
    height = float(page.size.height) if page is not None else 0.0
    if height and hasattr(bbox, "to_top_left_origin"):
        bbox = bbox.to_top_left_origin(page_height=height)
    x0, y0, x1, y1 = float(bbox.l), float(bbox.t), float(bbox.r), float(bbox.b)
    return page_no, (round(x0, 1), round(min(y0, y1), 1), round(x1, 1), round(max(y0, y1), 1))


def _table_rows(item: Any) -> list[list[str]]:
    data = getattr(item, "data", None)
    grid = getattr(data, "grid", None)
    if grid:
        return [[(getattr(c, "text", "") or "") for c in row] for row in grid]
    return []


def from_docling(doc: Any, path: Path) -> ParsedDoc:
    """Map a DoclingDocument onto pdfctx blocks."""
    b = Builder(path)
    pages = getattr(doc, "pages", None) or {}
    b.pages = max([1, *pages.keys()]) if pages else 1
    for item, _depth in doc.iterate_items():
        label = str(getattr(item, "label", "")).split(".")[-1].lower()
        page_no, box = _box(item, doc)
        b.page = page_no
        if label in ("page_header", "page_footer"):
            continue
        if label == "title":
            b.heading(item.text, 1, box)
        elif label == "section_header":
            b.heading(item.text, int(getattr(item, "level", 1) or 1) + 1, box)
        elif label == "table":
            caption = item.caption_text(doc) if hasattr(item, "caption_text") else ""
            b.table(_table_rows(item), caption, box)
        elif hasattr(item, "text") and item.text:
            text = item.text if label != "list_item" else f"• {item.text}"
            b.paragraph(text, box)
    b.pages = max(b.pages, b.page)
    return b.done()


def parse_with_docling(path: Path) -> ParsedDoc:
    global _converter
    try:
        from docling.document_converter import DocumentConverter
    except ImportError as e:  # pragma: no cover - depends on the optional extra
        raise ImportError('PDFCTX_PARSER=docling needs: pip install "pdfctx[docling]"') from e
    if _converter is None:
        _converter = DocumentConverter()
    try:
        result = _converter.convert(str(path))
    except Exception as e:
        return ParsedDoc(Path(path), Path(path).stem, 0, status="failed", error=str(e)[:200])
    return from_docling(result.document, Path(path))
