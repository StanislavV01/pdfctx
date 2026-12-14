"""Lines → headings, paragraphs and table blocks in reading order."""

from __future__ import annotations

import re
from collections import Counter
from itertools import pairwise

from .model import Line, RawBlock, union
from .tables import TableRegion, to_markdown

_NUMBERED = re.compile(r"^(\d+(\.\d+)*\.?\s+\S|(item|article|part|section|chapter)\s+[\w.]+|§\s*\d)", re.I)


def body_size(lines: list[Line]) -> float:
    """The most common font size, weighted by text length."""
    weights: Counter[float] = Counter()
    for ln in lines:
        weights[round(ln.size * 2) / 2] += len(ln.text)
    return weights.most_common(1)[0][0] if weights else 10.0


def is_heading(line: Line, body: float, standalone: bool) -> bool:
    text = line.text.strip()
    words = text.split()
    if not words or len(words) > 14 or (text.endswith((".", ",", ";")) and not _NUMBERED.match(text)):
        return False
    if not any(c.isalpha() for c in text):
        return False
    rest = words[1:] if len(words) > 1 and re.fullmatch(r"\d{1,2}(\.\d{1,3})*\.?", words[0]) else words
    numeric = sum(1 for w in rest if any(c.isdigit() for c in w) or w in {"%", "$"})
    if numeric * 2 >= len(rest):
        return False  # a table header row like "2018 2017 % change"
    if line.size >= 1.15 * body:
        return True
    if not standalone:
        return False
    if line.bold and len(words) <= 12:
        return True
    return bool(_NUMBERED.match(text)) and len(words) <= 12 and line.bold


def _join(lines: list[Line]) -> str:
    out = ""
    for ln in lines:
        t = ln.text.strip()
        out = out[:-1] + t if out.endswith("-") and t[:1].islower() else f"{out} {t}".strip()
    return out


def carry_table_headers(blocks: list[RawBlock]) -> int:
    """Give a table that continues from the previous page the header it lost at the page break.

    A filing often prints a table's column header ("2018 2017 2016") only on its first page. The part on
    the next page is found as a table of rows with no header, so its rows would be indexed as "col1: …".
    A table inherits the header of the last table on the previous page when:
    - it has no header of its own and is the first table on its page, with no heading above it there and
      no title of its own (a title that repeats the old one or says "continued" is fine);
    - the previous page's last table has a header, no heading follows it on that page, and both tables
      have the same number of value columns.
    Blocks are changed in place, in reading order, so a table running over three pages is carried twice.
    Returns how many tables got a header.
    """
    carried = 0
    for i, cur in enumerate(blocks):
        if cur.kind != "table" or not cur.rows or (cur.header and any(h.strip() for h in cur.header)):
            continue
        before = [b for b in blocks[:i] if b.page == cur.page]
        if any(b.kind in ("heading", "table") for b in before):
            continue
        prev_page = [b for b in blocks[:i] if b.page == cur.page - 1]
        last_table = max((k for k, b in enumerate(prev_page) if b.kind == "table"), default=None)
        if last_table is None:
            continue
        prev = prev_page[last_table]
        if any(b.kind == "heading" for b in prev_page[last_table + 1 :]):
            continue
        if not prev.header or not any(h.strip() for h in prev.header):
            continue
        width = len(cur.header) if cur.header else max(len(r) for r in cur.rows) - 1
        if len(prev.header) != width:
            continue
        # A title of its own above the rows starts a new table, unless it repeats the old one or says so.
        own = " ".join(cur.caption.lower().split())
        if own and "continued" not in own and own != " ".join(prev.caption.lower().split()):
            continue
        cur.header = list(prev.header)
        if not cur.caption:
            cur.caption = prev.caption
        cur.text = to_markdown(cur.header, cur.rows)
        carried += 1
    return carried


def group_blocks(lines: list[Line], body: float, tables: list[TableRegion]) -> list[RawBlock]:
    """Blocks for one page. `lines` are in reading order; table lines are replaced by table blocks."""
    owner: dict[int, TableRegion] = {}
    for t in tables:
        for k in t.line_idx:
            owner[k] = t
    gaps = [b.top - a.bottom for a, b in pairwise(lines) if 0 <= b.top - a.bottom < 3 * body]
    gaps.sort()
    usual_gap = gaps[len(gaps) // 2] if gaps else body * 0.35

    blocks: list[RawBlock] = []
    para: list[Line] = []
    emitted: set[int] = set()

    def flush() -> None:
        if para:
            blocks.append(
                RawBlock(
                    "paragraph",
                    para[0].page,
                    union([ln.bbox for ln in para]),
                    _join(para),
                    size=para[0].size,
                    bold=all(ln.bold for ln in para),
                )
            )
            para.clear()

    for k, ln in enumerate(lines):
        table = owner.get(k)
        if table is not None:
            flush()
            if id(table) not in emitted:
                emitted.add(id(table))
                blocks.append(
                    RawBlock(
                        "table",
                        table.page,
                        union([x.bbox for x in table.lines]),
                        to_markdown(table.header, table.rows),
                        size=body,
                        header=table.header,
                        rows=table.rows,
                        caption=table.caption,
                        lead_in=table.lead_in,
                    )
                )
            continue
        prev = lines[k - 1] if k else None
        nxt = lines[k + 1] if k + 1 < len(lines) else None
        gap_before = ln.top - prev.bottom if prev else 99.0
        gap_after = nxt.top - ln.bottom if nxt else 99.0
        new_column = prev is not None and (
            ln.top < prev.top - body or abs(ln.words[0].x0 - prev.words[0].x0) > 150
        )
        standalone = (gap_before > usual_gap * 1.3 or new_column) and (
            gap_after > usual_gap * 1.3 or nxt is None or (nxt.size < ln.size * 0.9) or (nxt.bold != ln.bold)
        )
        if is_heading(ln, body, standalone):
            flush()
            blocks.append(RawBlock("heading", ln.page, ln.bbox, ln.text.strip(), size=ln.size, bold=ln.bold))
            continue
        if para:
            last = para[-1]
            if (
                ln.top - last.bottom > max(usual_gap * 1.5, 2.0)
                or new_column
                or abs(ln.size - last.size) > 1.5
            ):
                flush()
        para.append(ln)
    flush()
    return blocks
