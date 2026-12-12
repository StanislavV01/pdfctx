"""Document cards: what a document is, for picking documents before passages.

Across many similar files (84 annual and quarterly reports, a folder of contracts) the hard part of a
question is often the document, not the passage: "3M's FY2018 capex" must land in 3M's 2018 10-K, not
in Boeing's or in 3M's 2022 report, which use the same words. Passages are poor evidence for that; the
cover page, title and file name say it directly. A card holds those, plus the years the document is
about, and is searched on its own before the passages.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .outline import Section
from .parse.model import ParsedDoc

CARD_CHARS = 3000  # cover text kept per card
_YEAR = re.compile(r"(?<!\d)(19[5-9]\d|20\d\d)(?!\d)")
# "For the fiscal year ended December 31, 2018", "quarterly period ended July 29, 2023", "fiscal 2023"
_PERIOD = re.compile(
    r"(?:(?:year|period|quarter|months)\s+ended|fiscal(?:\s+year)?|as\s+of)\s+(?:[A-Za-z]+\s+\d{1,2},?\s+)?"
    r"(19[5-9]\d|20\d\d)",
    re.I,
)
_SPLIT = re.compile(r"[_\-.\s]+|(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])")


@dataclass
class Card:
    text: str
    years: list[int]


def name_words(path: Path) -> str:
    """File name as words: 'AMCOR_2023Q4_EARNINGS.pdf' → 'AMCOR 2023 Q 4 EARNINGS'."""
    return " ".join(w for w in _SPLIT.split(Path(path).stem) if w)


def years_in(text: str) -> set[int]:
    return {int(y) for y in _YEAR.findall(text)}


def build_card(doc: ParsedDoc, sections: list[Section], *, use_file_name: bool = True) -> Card:
    cover_pages = {1, 2}
    cover = " ".join(b.text for b in doc.blocks if b.page in cover_pages)[:CARD_CHARS]
    top = [s.title for s in sections if s.level == 1][:40]
    name = name_words(doc.path) if use_file_name else ""
    # A document without a title of its own is titled by its file name: that is the file name too.
    title = doc.title if use_file_name or doc.title != doc.path.stem else ""
    years = years_in(name) | years_in(title) | {int(y) for y in _PERIOD.findall(cover)}
    text = "\n".join(x for x in (title, name, cover, " · ".join(top)) if x)
    return Card(text=text, years=sorted(years))


def query_years(query: str) -> list[int]:
    """Years a question is about, including the ones written as FY2018 or Q2'23 style tokens."""
    found = {int(y) for y in re.findall(r"(?:fy|cy|q[1-4])?[\s']?(19[5-9]\d|20\d\d)", query, re.I)}
    return sorted(found)
