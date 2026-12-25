"""Document cards: what a document is, for picking documents before passages.

Across many similar files (84 annual and quarterly reports, a folder of contracts) the hard part of a
question is often the document, not the passage: "3M's FY2018 capex" must land in 3M's 2018 10-K, not
in Boeing's or in 3M's 2022 report, which use the same words. Passages are poor evidence for that; the
cover page, title and file name say it directly. A card holds those, plus the years the document is
about, and is searched on its own before the passages.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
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


_YEAR_TOKEN = re.compile(r"(?<!\d)(?:fy|cy|q[1-4])?[\s'’]?(19[5-9]\d|20\d\d)(?!\d)", re.I)
_SHORT_QUARTER_YEAR = re.compile(r"(?<!\d)q[1-4][\s'’](\d{2})(?!\d)", re.I)


def query_years(query: str) -> list[int]:
    """Years a question is about, including the ones written as FY2018 or Q2'23 style tokens."""
    found = {int(y) for y in _YEAR_TOKEN.findall(query)}
    for short in _SHORT_QUARTER_YEAR.findall(query):
        year = int(short)
        found.add(year + (1900 if year >= 50 else 2000))
    return sorted(found)


# --- Names: which document a question names ------------------------------------------------------
#
# Card BM25 alone lets long, generic documents win ("operating margin", "adjusted EPS" appear on every
# earnings release cover), so a question about Lockheed Martin can route to Ulta's earnings release.
# The words a question capitalises (3M, Lockheed Martin, JnJ, JPM) name the document far more reliably,
# once words common to many cards (Inc, Company, Statement) are weighted down by their rarity.

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9&.'-]*")
_SENTENCE_START = re.compile(r"(?:^|[.?!:]\s+)([A-Za-z0-9][\w&.'-]*)")
# Capitalised words that are about money or periods, not names.
_NOT_NAMES = frozenset(
    """fy fq q1 q2 q3 q4 cy usd eur gbp eps gaap non-gaap ebit ebitda ebitda capex opex cogs sg&a r&d
    yoy qoq ttm ltm ceo cfo sec us u.s usa uk eu ir roe roa roi roic dpo dso dio ar ap pp&e ppe
    i we you my our answer calculate using based round cagr""".split()  # noqa: SIM905
)


# Words that start questions and instructions: capitalised there because they come first, not names.
_STARTERS = frozenset(
    """what which who whom whose when where why how is are was were do does did has have had can could
    will would should shall may might must please basing based using according taking looking among
    if assume assuming given calculate compute find list show explain describe summarize summarise
    consider compare as for in on at by from with the a an this that these those there it its our we
    you your i between since after before during under over about roughly approximately overall
    total net give tell provide identify estimate state answer""".split()  # noqa: SIM905
)


def _norm(token: str) -> str:
    t = token.lower().strip(".'-")
    return t[:-2] if t.endswith("'s") else t


def name_terms(query: str) -> list[str]:
    """Words a question capitalises mid-sentence, or that mix digits and letters (3M), as lower case."""
    starts = {m.start(1) for m in _SENTENCE_START.finditer(query)}
    out: dict[str, None] = {}
    for m in _TOKEN.finditer(query):
        raw = m.group(0)
        t = _norm(raw)
        if not t or t in _NOT_NAMES or re.fullmatch(r"(fy|cy|q[1-4])?'?(19|20)?\d\d|\d+(\.\d+)?%?", t):
            continue
        capital = raw[0].isupper() or any(c.isupper() for c in raw[1:])
        mixed = any(c.isdigit() for c in t) and any(c.isalpha() for c in t)
        first = m.start() in starts
        if mixed or (capital and (not first or t not in _STARTERS or any(c.isupper() for c in raw[1:]))):
            out.setdefault(t, None)
    return list(out)


@dataclass
class NameIndex:
    """Tokens of each card, and how rare each token is across cards, for name_scores()."""

    tokens: dict[str, set[str]] = field(default_factory=dict)
    idf: dict[str, float] = field(default_factory=dict)

    @classmethod
    def build(cls, cards: list[tuple[str, str]]) -> NameIndex:
        tokens = {}
        for doc_id, text in cards:
            words = {_norm(w) for w in _TOKEN.findall(text)}
            # "Coca-Cola" also as "coca" and "cola" and "cocacola"; "Johnson & Johnson" as "jnj"-like
            # forms come from tickers on the cover page.
            extra = set()
            for w in words:
                parts = [p for p in re.split(r"[-&.']", w) if p]
                if len(parts) > 1:
                    extra.update(parts)
                    extra.add("".join(parts))
            tokens[doc_id] = words | extra
        n = max(len(tokens), 1)
        df: dict[str, int] = {}
        for ws in tokens.values():
            for w in ws:
                df[w] = df.get(w, 0) + 1
        idf = {w: math.log(1 + n / c) for w, c in df.items()}
        return cls(tokens, idf)

    def score(self, doc_id: str, terms: list[str]) -> float:
        """0..1: the rarity-weighted share of the question's name words found on this card."""
        words = self.tokens.get(doc_id)
        if not words or not terms:
            return 0.0
        total = got = 0.0
        squashed = "".join(terms)
        for t in terms:
            w = self.idf.get(t)
            if w is None and not (len(t) >= 3 and any(x.startswith(t) for x in words)):
                continue  # on no card at all: says nothing about which document is meant
            w = w if w is not None else math.log(1 + len(self.tokens))
            total += w
            if t in words:
                got += w
            elif len(t) >= 3 and any(x.startswith(t) for x in words if len(x) > len(t)):
                got += 0.5 * w  # JPM → jpmorgan
        # Multi-word names written as one token on the card: "Lockheed Martin" → LOCKHEEDMARTIN.
        if got < total and len(terms) > 1 and squashed in words:
            got = total
        return got / total if total else 0.0
