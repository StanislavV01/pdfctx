"""DOCX and PPTX, read straight from their XML with the standard library (no extra dependency).

DOCX: heading levels come from paragraph styles (Heading 1-9) or outline levels, and a Title-style
paragraph names the document; pages come
from the page breaks Word recorded when it last laid the document out, or from explicit breaks.
PPTX: one page per slide; the slide title is a level-1 heading; shapes keep their boxes in points;
speaker notes are kept as a paragraph.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from .build import Builder
from .model import BBox, ParsedDoc

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
DC = "{http://purl.org/dc/elements/1.1/}"
EMU_PER_POINT = 12700
MAX_XML_BYTES = 200 * 1024 * 1024  # a zip bomb guard: no single part may inflate past this

_HEADING_NAME = re.compile(r"^heading\s*(\d)$", re.I)


def _read(z: zipfile.ZipFile, name: str) -> ET.Element | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        raise ValueError(f"{name} is too large")
    return ET.fromstring(z.read(info))


def _core_title(z: zipfile.ZipFile) -> str:
    core = _read(z, "docProps/core.xml")
    node = core.find(f"{DC}title") if core is not None else None
    return (node.text or "").strip() if node is not None else ""


def _failed(path: Path, e: Exception) -> ParsedDoc:
    msg = str(e).strip().splitlines()[0][:200] if str(e).strip() else type(e).__name__
    status = "encrypted" if isinstance(e, zipfile.BadZipFile) and _is_ole(path) else "failed"
    return ParsedDoc(path, path.stem, 0, status=status, error=msg)


def _is_ole(path: Path) -> bool:
    """Password-protected Office files are OLE containers, not zips."""
    with path.open("rb") as f:
        return f.read(8) == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


# ---------------------------------------------------------------- DOCX


TITLE = -1  # the document's title paragraph: names the document, is not a section


def _docx_styles(z: zipfile.ZipFile) -> dict[str, int]:
    """Style id → heading level (0 = not a heading, TITLE = title), following basedOn chains."""
    root = _read(z, "word/styles.xml")
    if root is None:
        return {}
    raw: dict[str, tuple[str, int | None, str | None]] = {}
    for st in root.iter(f"{W}style"):
        sid = st.get(f"{W}styleId") or ""
        name_el = st.find(f"{W}name")
        name = (name_el.get(f"{W}val") or "") if name_el is not None else ""
        lvl_el = st.find(f"{W}pPr/{W}outlineLvl")
        lvl = int(lvl_el.get(f"{W}val") or 9) if lvl_el is not None else None
        based = st.find(f"{W}basedOn")
        raw[sid] = (name, lvl, based.get(f"{W}val") if based is not None else None)

    def level(sid: str, depth: int = 0) -> int:
        if sid not in raw or depth > 10:
            return 0
        name, lvl, based = raw[sid]
        if name.lower() == "title":
            return TITLE
        m = _HEADING_NAME.match(name)
        if m:
            return int(m.group(1))
        if lvl is not None:
            return lvl + 1 if lvl < 9 else 0
        return level(based, depth + 1) if based else 0

    return {sid: level(sid) for sid in raw}


def _docx_text(el: ET.Element) -> str:
    out: list[str] = []
    for node in el.iter():
        if node.tag == f"{W}t":
            out.append(node.text or "")
        elif node.tag == f"{W}tab":
            out.append(" ")
        elif node.tag in (f"{W}br", f"{W}cr"):
            out.append("\n" if node.get(f"{W}type") != "page" else " ")
    return "".join(out)


def _docx_items(parent: ET.Element, *tags: str):
    """Matching children in reading order, looking through content controls only."""
    for child in parent:
        if child.tag in tags:
            yield child
        elif child.tag == f"{W}sdt":
            content = child.find(f"{W}sdtContent")
            if content is not None:
                yield from _docx_items(content, *tags)


def _docx_cell_text(tc: ET.Element) -> str:
    return " ".join(_docx_text(p) for p in tc.iter(f"{W}p")).strip()


def _docx_table(tbl: ET.Element) -> list[list[str]]:
    rows = []
    for tr in _docx_items(tbl, f"{W}tr"):
        row: list[str] = []
        for tc in _docx_items(tr, f"{W}tc"):
            props = tc.find(f"{W}tcPr")
            span = 1
            merged = False
            if props is not None:
                gs = props.find(f"{W}gridSpan")
                span = int(gs.get(f"{W}val") or 1) if gs is not None else 1
                vm = props.find(f"{W}vMerge")
                merged = vm is not None and vm.get(f"{W}val") != "restart"
            row.append("" if merged else _docx_cell_text(tc))
            row.extend([""] * (span - 1))
        rows.append(row)
    return rows


def parse_docx(path: Path) -> ParsedDoc:
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as z:
            doc = _read(z, "word/document.xml")
            if doc is None:
                raise ValueError("not a Word document (no word/document.xml)")
            styles = _docx_styles(z)
            meta_title = _core_title(z)
    except Exception as e:
        return _failed(path, e)

    body = doc.find(f"{W}body")
    b = Builder(path)
    if body is None:
        return b.done(meta_title)
    rendered = any(True for _ in body.iter(f"{W}lastRenderedPageBreak"))
    caption = ""
    for item in _docx_items(body, f"{W}p", f"{W}tbl"):
        if item.tag == f"{W}tbl":
            b.table(_docx_table(item), caption)
            caption = ""
            continue
        ppr = item.find(f"{W}pPr")
        breaks = (
            sum(1 for _ in item.iter(f"{W}lastRenderedPageBreak"))
            if rendered
            else sum(1 for br in item.iter(f"{W}br") if br.get(f"{W}type") == "page")
            + (1 if ppr is not None and ppr.find(f"{W}pageBreakBefore") is not None else 0)
        )
        if breaks and b.blocks:
            b.next_page(b.page + breaks)
        text = _docx_text(item)
        if not text.strip():
            continue
        level = 0
        if ppr is not None:
            st = ppr.find(f"{W}pStyle")
            if st is not None:
                sid = st.get(f"{W}val") or ""
                level = styles.get(sid, 0)
                if sid.lower() == "caption":
                    caption = text
                    continue
            ol = ppr.find(f"{W}outlineLvl")
            if ol is not None and int(ol.get(f"{W}val") or 9) < 9:
                level = int(ol.get(f"{W}val") or 0) + 1
        if level == TITLE:
            b.title = b.title or text.strip()
        elif level:
            b.heading(text, level)
        else:
            b.paragraph(text)
    return b.done(meta_title)


# ---------------------------------------------------------------- PPTX


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    """Relationship id → target part path, for one part."""
    p = PurePosixPath(part)
    root = _read(z, str(p.parent / "_rels" / f"{p.name}.rels"))
    out: dict[str, str] = {}
    if root is None:
        return out
    for rel in root.iter(f"{PKG_REL}Relationship"):
        target = rel.get("Target") or ""
        if rel.get("TargetMode") == "External":
            continue
        resolved = PurePosixPath(target.lstrip("/")) if target.startswith("/") else p.parent / target
        parts: list[str] = []
        for seg in resolved.parts:
            if seg == "..":
                if parts:
                    parts.pop()
            elif seg != ".":
                parts.append(seg)
        out[rel.get("Id") or ""] = "/".join(parts)
    return out


def _shape_box(sp: ET.Element) -> BBox:
    xfrm = sp.find(f"{P}spPr/{A}xfrm")
    if xfrm is None:
        xfrm = sp.find(f"{P}xfrm")
    off = xfrm.find(f"{A}off") if xfrm is not None else None
    ext = xfrm.find(f"{A}ext") if xfrm is not None else None
    if off is None or ext is None:
        return (0.0, 0.0, 0.0, 0.0)
    x, y = int(off.get("x") or 0) / EMU_PER_POINT, int(off.get("y") or 0) / EMU_PER_POINT
    w, h = int(ext.get("cx") or 0) / EMU_PER_POINT, int(ext.get("cy") or 0) / EMU_PER_POINT
    return (round(x, 1), round(y, 1), round(x + w, 1), round(y + h, 1))


def _paragraphs(tx: ET.Element) -> str:
    out = []
    for p in tx.iter(f"{A}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{A}t":
                parts.append(node.text or "")
            elif node.tag == f"{A}br":
                parts.append("\n")
        text = "".join(parts)
        if text.strip():
            out.append(text)
    return "\n".join(out)


def _placeholder(sp: ET.Element) -> str:
    ph = sp.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
    return (ph.get("type") or "body") if ph is not None else ""


def _slide_shapes(tree: ET.Element):
    """Shapes and tables in z-order, looking into groups."""
    for child in tree:
        if child.tag == f"{P}sp":
            yield child
        elif child.tag == f"{P}grpSp":
            yield from _slide_shapes(child)
        elif child.tag == f"{P}graphicFrame":
            yield child


def _pptx_table(frame: ET.Element) -> list[list[str]]:
    tbl = next(frame.iter(f"{A}tbl"), None)
    if tbl is None:
        return []
    return [[_paragraphs(tc) for tc in tr.findall(f"{A}tc")] for tr in tbl.findall(f"{A}tr")]


def parse_pptx(path: Path) -> ParsedDoc:
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as z:
            pres = _read(z, "ppt/presentation.xml")
            if pres is None:
                raise ValueError("not a PowerPoint file (no ppt/presentation.xml)")
            rels = _rels(z, "ppt/presentation.xml")
            order = [
                rels.get(s.get(f"{R}id") or "", "")
                for s in pres.iter(f"{P}sldId")
                if rels.get(s.get(f"{R}id") or "")
            ]
            meta_title = _core_title(z)
            slides = []
            for part in order:
                root = _read(z, part)
                notes_root = None
                for target in _rels(z, part).values():
                    if "notesSlide" in target:
                        notes_root = _read(z, target)
                slides.append((root, notes_root))
    except Exception as e:
        return _failed(path, e)

    b = Builder(path)
    for n, (root, notes_root) in enumerate(slides, start=1):
        b.next_page(n)
        tree = root.find(f"{P}cSld/{P}spTree") if root is not None else None
        if tree is None:
            continue
        shapes = list(_slide_shapes(tree))
        title = next((s for s in shapes if _placeholder(s) in ("title", "ctrTitle")), None)
        if title is not None and _paragraphs(title).strip():
            b.heading(_paragraphs(title), 1, _shape_box(title))
        else:
            b.heading(f"Slide {n}", 1)
        if n == 1 and title is not None and not b.title:
            b.title = _paragraphs(title).replace("\n", " ").strip()
        for s in shapes:
            if s is title or _placeholder(s) in ("sldNum", "dt", "ftr"):
                continue
            if s.tag == f"{P}graphicFrame":
                b.table(_pptx_table(s), bbox=_shape_box(s))
                continue
            body = s.find(f"{P}txBody")
            if body is not None:
                b.paragraph(_paragraphs(body), _shape_box(s))
        if notes_root is not None:
            texts = [
                _paragraphs(s.find(f"{P}txBody"))
                for s in notes_root.iter(f"{P}sp")
                if _placeholder(s) == "body" and s.find(f"{P}txBody") is not None
            ]
            notes = "\n".join(t for t in texts if t.strip())
            if notes:
                b.paragraph(f"Speaker notes: {notes}")
    b.pages = max(b.pages, len(slides))
    return b.done(meta_title)
