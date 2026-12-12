"""Section intent: open-ended questions and the sections that answer them.

"Has Boeing reported any materially important ongoing legal battles?" shares almost no words with the
paragraph that answers it, which sits under "Item 3. Legal Proceedings" or "Commitments and
Contingencies". Filings, contracts and reports put each kind of answer under a predictable heading, so a
question's intent is mapped to heading patterns and units whose section path matches are favoured
(SearchConfig.section_boost). The map follows the standard 10-K item list and the usual note titles; it
was written from that structure, not fitted to benchmark questions.
"""

from __future__ import annotations

import re

# (intent, question pattern, section-title pattern)
_INTENTS: list[tuple[str, str, str]] = [
    (
        "legal",
        r"legal|lawsuit|litigat|court|sued|\bsuits?\b|proceeding|antitrust|investigation|settlement",
        r"legal\s+(?:proceedings|matters)|litigation|contingenc",
    ),
    (
        "acquisitions",
        r"acqui|merger|takeover|bought\s+(?:a|the)\s+compan",
        r"acquisition|business\s+combination|purchase\s+of\s+business",
    ),
    (
        "divestiture",
        r"spin(?:s|ning)?.?off|spun\s+off|separation|divest|carve.?out|discontinued",
        r"spin|separation|divest|discontinued\s+operations|disposition",
    ),
    (
        "customers",
        r"customer|clients?\b|who\s+(?:buys|pays)|concentration|card\s*members?",
        r"customer|concentration|major\s+clients|card\s*member",
    ),
    (
        "geography",
        r"geograph|countr|where\s+.*\boperat|regions?\s+.*\boperat|international\s+(?:presence|operations)",
        r"geographic|international\s+operations|properties|segment\s+information|locations",
    ),
    (
        "risk",
        r"\brisks?\b|cyclical|seasonal|exposure|headwind|uncertaint|vulnerab",
        r"risk\s+factors|seasonality|cyclical|market\s+risk|quantitative\s+and\s+qualitative",
    ),
    (
        "people",
        r"\bceo\b|\bcfo\b|chief\s+executive|executive\s+officer|board\s+of\s+directors|management\s+team",
        r"executive\s+officers|directors|management|leadership|officers\s+of\s+the\s+registrant",
    ),
    (
        "business",
        r"industry|what\s+does\s+.*\bdo\b|business\s+model|primarily\s+operate|products?\s+and\s+services"
        r"|line\s+of\s+business|core\s+business",
        r"item\s+1\.?\s*business|^business|overview|general\s+development|description\s+of\s+(?:the\s+)?business",
    ),
    (
        "dividends",
        r"dividend|buyback|repurchas|return(?:ed|ing)?\s+.*\bto\s+shareholders",
        r"dividend|repurchase|market\s+for\s+(?:the\s+)?registrant|shareholders.?\s+equity|capital\s+return",
    ),
    (
        "debt",
        r"\bdebt\b|borrowing|credit\s+facilit|notes\s+due|bonds?\b|leverage",
        r"debt|borrowings|credit\s+(?:facilit|agreement)|financing\s+arrangements|liquidity",
    ),
    (
        "pensions",
        r"pension|retire(?:e|ment)|postretirement|benefit\s+plans?",
        r"pension|retire|postretirement|benefit\s+plans|employee\s+benefit",
    ),
    (
        "tax",
        r"tax\s+rate|income\s+tax|effective\s+tax",
        r"income\s+tax|taxes\s+on\s+income|provision\s+for\s+tax",
    ),
    (
        "outlook",
        r"guidance|outlook|forecast|expect(?:s|ed)?\s+to|projected|next\s+(?:year|quarter)",
        r"outlook|guidance|forward.looking|expectations",
    ),
    (
        "capital",
        r"capital\s+(?:ratio|adequacy)|\bcet1\b|tier\s+1|liquidat|book\s+value|net\s+worth",
        r"capital\s+(?:management|resources|ratios)|regulatory\s+capital|stockholders.?\s+equity",
    ),
]
_COMPILED = [(name, re.compile(q, re.I), re.compile(s, re.I)) for name, q, s in _INTENTS]


def question_intents(query: str) -> list[str]:
    """Names of the intents a question shows, in map order; empty for most line-item questions."""
    return [name for name, q, _ in _COMPILED if q.search(query)]


def section_pattern(intents: list[str]) -> re.Pattern | None:
    """One pattern matching the section titles that answer any of the given intents."""
    parts = [s.pattern for name, _, s in _COMPILED if name in intents]
    return re.compile("|".join(f"(?:{p})" for p in parts), re.I | re.M) if parts else None


def section_path(context: str) -> str:
    """The section part of a unit's context ("Title › Item 3. Legal Proceedings."), one title per line,
    without the document title, so a title such as "Legal Services Inc" does not match."""
    parts = [p.strip() for p in (context or "").split("›")]
    return "\n".join(parts[1:])
