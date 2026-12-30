"""HTML, Markdown and plain text: headings, paragraphs, lists and tables, all on page 1."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from .build import Builder
from .model import ParsedDoc

MAX_TEXT_BYTES = 50 * 1024 * 1024


def _read_text(path: Path) -> str:
    data = path.read_bytes()[:MAX_TEXT_BYTES]
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _failed(path: Path, e: Exception) -> ParsedDoc:
    return ParsedDoc(path, path.stem, 0, status="failed", error=(str(e) or type(e).__name__)[:200])


# ---------------------------------------------------------------- HTML

_SKIP = {"script", "style", "noscript", "template", "svg", "head", "nav", "button", "select", "form"}
_BLOCK = {
    "p", "div", "section", "article", "main", "aside", "header", "footer", "li", "ul", "ol", "dl", "dt", "dd",
    "blockquote", "pre", "figure", "figcaption", "address", "details", "summary", "hr", "br", "body",
}  # fmt: skip
_HEADING = re.compile(r"^h([1-6])$")


class _HtmlReader(HTMLParser):
    def __init__(self, builder: Builder):
        super().__init__(convert_charrefs=True)
        self.b = builder
        self.skip = 0
        self.buf: list[str] = []
        self.heading: int = 0
        self.in_title = False
        self.title = ""
        self.tables: list[dict] = []  # a stack: tables can nest

    # text currently collected goes to the innermost open table cell, else to the paragraph buffer
    def _sink(self) -> list[str]:
        if self.tables and self.tables[-1]["cell"] is not None:
            return self.tables[-1]["cell"]
        if self.tables and self.tables[-1]["in_caption"]:
            return self.tables[-1]["caption"]
        return self.buf

    def _flush(self) -> None:
        text = "".join(self.buf)
        self.buf = []
        if not text.strip():
            return
        if self.heading:
            self.b.heading(text, self.heading)
        else:
            self.b.paragraph(text)

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP or (tag == "title" and not self.tables):
            if tag == "title":
                self.in_title = True
            else:
                self.skip += 1
            return
        if self.skip:
            return
        m = _HEADING.match(tag)
        if self.heading and (tag in _BLOCK or tag == "table" or m) and not self.tables:
            self._flush()  # a heading HTML left open ends where the next block starts
            self.heading = 0
        if tag == "table":
            if not self.tables:
                self._flush()
            self.tables.append({"rows": [], "row": None, "cell": None, "caption": [], "in_caption": False})
        elif self.tables and tag == "tr":
            self._end_cell()  # </td> and </tr> are optional in HTML
            t = self.tables[-1]
            if t["row"] is not None:
                t["rows"].append(t["row"])
            t["row"] = []
        elif self.tables and tag in ("td", "th"):
            self._end_cell()
            t = self.tables[-1]
            if t["row"] is None:
                t["row"] = []
            t["cell"] = []
            t["span"] = next((int(v) for k, v in attrs if k == "colspan" and (v or "").isdigit()), 1)
        elif self.tables and tag == "caption":
            self.tables[-1]["in_caption"] = True
        elif m and not self.tables:
            self._flush()
            self.heading = int(m.group(1))
        elif tag in _BLOCK:
            if self.tables:
                self._sink().append(" ")
            else:
                self._flush()
                if tag == "li":
                    self.buf.append("• ")

    def _end_cell(self) -> None:
        t = self.tables[-1]
        if t["cell"] is not None:
            if t["row"] is None:
                t["row"] = []
            t["row"].append("".join(t["cell"]).strip())
            t["row"].extend([""] * (t.get("span", 1) - 1))
            t["cell"] = None

    def handle_endtag(self, tag):
        if tag == "title" and self.in_title:
            self.in_title = False
            return
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if not self.tables:
            if _HEADING.match(tag) and self.heading:
                self._flush()
                self.heading = 0
            elif tag in _BLOCK:
                self._flush()
            return
        t = self.tables[-1]
        if tag in ("td", "th"):
            self._end_cell()
        elif tag == "tr" and t["row"] is not None:
            self._end_cell()
            t["rows"].append(t["row"])
            t["row"] = None
        elif tag == "caption":
            t["in_caption"] = False
        elif tag == "table":
            self._end_cell()
            self.tables.pop()
            if t["row"]:
                t["rows"].append(t["row"])
            caption = "".join(t["caption"]).strip()
            if self.tables:  # a nested table: keep its text inside the outer cell
                inner = " ".join(" ".join(r) for r in t["rows"])
                self._sink().append(f" {caption} {inner} ")
            else:
                self.b.table(t["rows"], caption)

    def handle_data(self, data):
        if self.in_title:
            self.title += data
            return
        if self.skip:
            return
        self._sink().append(data)

    def close(self):
        super().close()
        while self.tables:
            self.handle_endtag("table")
        self._flush()


def parse_html(path: Path) -> ParsedDoc:
    path = Path(path)
    try:
        text = _read_text(path)
        b = Builder(path)
        reader = _HtmlReader(b)
        reader.feed(text)
        reader.close()
    except Exception as e:
        return _failed(path, e)
    return b.done(reader.title)


# ---------------------------------------------------------------- Markdown and plain text

_ATX = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_SETEXT = re.compile(r"^(=+|-+)\s*$")
_FENCE = re.compile(r"^(`{3,}|~{3,})")
_TABLE_SEP = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)]


def _inline(text: str) -> str:
    """Drop the markup an agent does not need: emphasis, code ticks, link targets, images."""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])([*_])(?!\s)(.+?)(?<!\s)\1(?![\w*])", r"\2", text)
    return text.replace("`", "")


def parse_markdown(path: Path, *, plain: bool = False) -> ParsedDoc:
    path = Path(path)
    try:
        lines = _read_text(path).replace("\r\n", "\n").split("\n")
    except Exception as e:
        return _failed(path, e)
    b = Builder(path)
    i = 0
    if not plain and lines and lines[0].strip() == "---":  # YAML front matter
        end = next((k for k in range(1, len(lines)) if lines[k].strip() in ("---", "...")), None)
        if end is not None:
            title = next((ln.split(":", 1)[1] for ln in lines[1:end] if ln.lower().startswith("title:")), "")
            b.title = title.strip().strip("\"'")
            i = end + 1
    para: list[str] = []

    def flush():
        if para:
            b.paragraph(_inline("\n".join(para)) if not plain else "\n".join(para))
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if plain:
            if stripped:
                para.append(stripped)
            else:
                flush()
            i += 1
            continue
        opening = _FENCE.match(stripped)
        if opening:
            flush()
            fence = opening.group(1)
            code = []
            i += 1
            while i < len(lines):
                candidate = lines[i].strip()
                # A closing fence has the same marker, at least the opening length, and no info string.
                if candidate.startswith(fence) and not candidate.strip(fence[0]):
                    break
                code.append(lines[i])
                i += 1
            b.paragraph("\n".join(code))
            i += 1
            continue
        m = _ATX.match(stripped)
        if m:
            flush()
            b.heading(_inline(m.group(2)), len(m.group(1)))
            i += 1
            continue
        if (
            stripped
            and i + 1 < len(lines)
            and _SETEXT.match(lines[i + 1].strip())
            and not para
            and "|" not in stripped
        ):
            b.heading(_inline(stripped), 1 if lines[i + 1].strip().startswith("=") else 2)
            i += 2
            continue
        if "|" in stripped and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1].strip()):
            flush()
            rows = [_cells(stripped)]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            b.table([[_inline(c) for c in r] for r in rows])
            continue
        if not stripped:
            flush()
        else:
            para.append(re.sub(r"^([-*+]|\d+[.)])\s+", "• ", stripped))
        i += 1
    flush()
    return b.done()
