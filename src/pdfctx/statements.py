"""Primary financial statements: which pages hold them, and which a question needs.

Line-item questions ("Amcor's net AR", "Block's revenue growth", "Adobe's free cash flow") are answered
on the balance sheet, income statement or cash flow statement, but BM25 often prefers the MD&A pages
that talk about the same items in prose. A page is tagged with the statement it holds, from its title
near the top or from the row labels only that statement has; a question is mapped to the statements
its words live on; search then favours tagged pages (SearchConfig.statement_boost).

Tags are computed from the stored blocks the first time a document is searched and cached in memory,
so existing indexes need no rebuild.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

BALANCE, INCOME, CASH, SEGMENT = "balance", "income", "cash", "segment"

_TITLES = {
    BALANCE: re.compile(r"balance\s+sheets?|statements?\s+of\s+financial\s+(?:position|condition)", re.I),
    INCOME: re.compile(
        r"statements?\s+of\s+(?:consolidated\s+)?(?:income|operations|earnings)(?!\s+and\s+compre)"
        r"|income\s+statements?|statements?\s+of\s+(?:comprehensive\s+)?(?:income|loss)",
        re.I,
    ),
    CASH: re.compile(r"statements?\s+of\s+cash\s+flows?|cash\s+flows?\s+statements?", re.I),
    # Results by segment, region or product line (a note, an MD&A table or a press-release table).
    SEGMENT: re.compile(
        r"(?:business|operating|reportable)\s+segments?|segment\s+(?:results|information|data|reporting)"
        r"|by\s+(?:business\s+)?segment|by\s+geographic|geographic\s+(?:area|information|region)"
        r"|by\s+(?:region|product\s+(?:line|category))",
        re.I,
    ),
}
# Row labels that, together, only that statement has.
_ROWS = {
    BALANCE: [r"total\s+assets", r"total\s+(?:current\s+)?liabilities|total\s+equity|shareholders.\s+equity"],
    INCOME: [
        r"net\s+(?:income|earnings|loss)",
        r"(?:total\s+)?(?:net\s+)?(?:revenues?|sales)",
        r"per\s+share|operating\s+(?:income|profit)|income\s+before|cost\s+of\s+(?:sales|revenues?|goods)",
    ],
    CASH: [r"operating\s+activities", r"investing\s+activities|financing\s+activities"],
    SEGMENT: [r"(?!x)x"],  # titles only: segment tables have no row labels of their own
}
_ROWS_RE = {k: [re.compile(p, re.I) for p in v] for k, v in _ROWS.items()}
TOP_CHARS = 400  # a title counts only near the top of the page, not "see the Consolidated Balance Sheets"

# Words a question uses → the statements those items live on.
_QUERY = [
    (
        BALANCE,
        r"balance\s+sheet|financial\s+position|total\s+assets|liabilit|receivable|payable|\bar\b|\bap\b"
        r"|inventor|working\s+capital|quick\s+ratio|current\s+ratio|shareholders?.?\s+equity|book\s+value"
        r"|pp&e|property,?\s+plant|fixed\s+asset|\bdebt\b|\bdpo\b|\bdso\b|\bdio\b|turnover|liquidity",
    ),
    (
        INCOME,
        r"income\s+statement|statement\s+of\s+operations|p&l|revenue|\bsales\b|top\s*line|net\s+income"
        r"|net\s+earnings|\beps\b|margin|cogs|cost\s+of\s+(?:goods|sales|revenue)|gross\s+profit"
        r"|operating\s+income|ebitda?\b|\bdpo\b|\bdio\b|turnover|interest\s+expense|effective\s+tax",
    ),
    (
        CASH,
        r"cash\s+flow|capex|capital\s+expenditure|free\s+cash|dividends?\s+paid|cash\s+dividends"
        r"|payout|depreciation|amortization|repurchase|buyback|operating\s+activities|investing|financing"
        r"|cash\s+conversion",
    ),
    (
        SEGMENT,
        r"segment|\bregions?\b|regional|geograph|division|business\s+units?|product\s+categor"
        r"|by\s+(?:market|country)|domestic|international\s+sales|u\.?s\.?\s+sales",
    ),
]
_QUERY_RE = [(k, re.compile(p, re.I)) for k, p in _QUERY]


def query_kinds(query: str) -> set[str]:
    """Statements a question's items live on; empty when it asks about none. A question about segments
    or regions wants the segment tables, not the consolidated statements that share its words."""
    kinds = {k for k, rx in _QUERY_RE if rx.search(query)}
    return {SEGMENT} if SEGMENT in kinds else kinds


def page_kinds(blocks: Iterable) -> dict[int, set[str]]:
    """{page: statements on it} from a document's blocks (anything with .page, .kind, .text, .rows)."""
    by_page: dict[int, list] = {}
    for b in blocks:
        by_page.setdefault(b.page, []).append(b)
    out: dict[int, set[str]] = {}
    for page, items in by_page.items():
        top = " ".join(b.text for b in items if b.kind != "table")[:TOP_CHARS]
        heads = " ".join(b.text for b in items if b.kind == "heading")
        captions = " ".join(getattr(b, "caption", None) or "" for b in items)
        labels = " ".join(_row_labels(b) for b in items if b.kind == "table")
        kinds = set()
        for kind, rx in _TITLES.items():
            titled = rx.search(top) or rx.search(heads) or rx.search(captions)
            if titled or (labels and all(p.search(labels) for p in _ROWS_RE[kind])):
                kinds.add(kind)
        if kinds:
            out[page] = kinds
    return out


def _row_labels(block) -> str:
    rows = getattr(block, "rows", None)
    if isinstance(rows, str):
        import json

        try:
            rows = json.loads(rows)
        except ValueError:
            rows = None
    if rows:
        return " ".join(str(r[0]) for r in rows if r)
    return block.text or ""
