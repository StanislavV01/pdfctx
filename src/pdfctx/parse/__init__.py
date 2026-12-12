from __future__ import annotations

from pathlib import Path

from .model import BBox, Line, ParsedDoc, RawBlock, Word
from .office import parse_docx, parse_pptx
from .pdf import parse_pdf
from .text import parse_html, parse_markdown

# Suffix → parser. Everything becomes the same blocks: headings, paragraphs and tables with pages.
PARSERS = {
    ".pdf": parse_pdf,
    ".docx": parse_docx,
    ".pptx": parse_pptx,
    ".html": parse_html,
    ".htm": parse_html,
    ".md": parse_markdown,
    ".markdown": parse_markdown,
    ".txt": lambda p: parse_markdown(p, plain=True),
}
SUPPORTED_SUFFIXES = frozenset(PARSERS)


def parse_document(path: Path) -> ParsedDoc:
    """Parse any supported file. Never raises for a bad file; an unknown suffix is a `failed` document."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from . import docling_backend

        if docling_backend.wanted():
            return docling_backend.parse_with_docling(path)
    parser = PARSERS.get(suffix)
    if parser is None:
        error = f"unsupported file type: {suffix or 'none'}"
        return ParsedDoc(path, path.stem, 0, status="failed", error=error)
    return parser(path)


__all__ = [
    "SUPPORTED_SUFFIXES",
    "BBox",
    "Line",
    "ParsedDoc",
    "RawBlock",
    "Word",
    "parse_document",
    "parse_pdf",
]
