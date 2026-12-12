"""Retrieval pipeline: BM25 (FTS5) → optional dense vectors → RRF → optional rerank."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .cards import query_years
from .embed import Embedder, Reranker
from .errors import PdfctxError
from .glossary import expand
from .store import Store

_WORD = re.compile(r"\w+", re.UNICODE)
# Question words and fillers that only add noise to OR-queries.
STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "give",
        "had",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "of",
        "on",
        "or",
        "our",
        "please",
        "response",
        "shown",
        "should",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "this",
        "those",
        "to",
        "using",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "relying",
        "details",
        "based",
        "question",
        "answer",
    ]
)


def fts_query(text: str) -> str | None:
    """Turn free text into a safe FTS5 query: quoted word tokens joined with OR. None if nothing remains."""
    words = [w for w in _WORD.findall(text.lower()) if w not in STOPWORDS]
    if not words:
        words = _WORD.findall(text.lower())
    seen: dict[str, None] = {}
    for w in words:
        seen.setdefault(w.replace('"', ""), None)
    terms = [f'"{w}"' for w in seen if w]
    return " OR ".join(terms) if terms else None


@dataclass
class SearchConfig:
    bm25: bool = True
    vectors: bool = False
    rerank: bool = False
    # Defaults tuned on the same FinanceBench questions that are reported (no held-out split);
    # see bench/results/CHANGELOG.md.
    k_candidates: int = 200
    rerank_top: int = 30
    context_weight: float = 1.0
    heading_weight: float = 0.5
    page_boost: float = 1.0  # add this share of the best other match on the same page
    per_page_cap: int | None = 1  # at most this many results from one page
    glossary: bool = True  # expand finance terms into line-item words (glossary.py) for BM25
    # Corpus scope (no doc_ids, more documents than route_docs): rank documents by their cards first.
    route_docs: int = 3  # 0 = off
    route_mode: str = "boost"  # "filter": search only the routed documents; "boost": favour them
    route_weight: float = 1.0  # boost mode: a routed document's units score up to (1 + weight) ×
    year_bonus: float = 1.0  # card score added when the document is about a year the query names
    # "bm25": with one ranking (no vectors), score by BM25 strength relative to the best match, so a
    # passage that matches every word beats two weak matches on one page. "rrf": rank positions only.
    fusion: str = "bm25"


@dataclass
class Hit:
    unit_id: str
    block_id: str
    doc_id: str
    unit_kind: str
    score: float


def _scope_sql(doc_ids: list[str] | None) -> tuple[str, list[str]]:
    if doc_ids is None:
        return "", []
    return f" AND u.doc_id IN ({','.join('?' * len(doc_ids))})", list(doc_ids)


def _bm25_scored(
    store: Store, query: str, doc_ids: list[str] | None, cfg: SearchConfig
) -> list[tuple[int, float]]:
    """(rowid, strength) best first; strength is -bm25, so higher is better."""
    q = fts_query(query)
    if q is None or doc_ids == []:
        return []
    scope, args = _scope_sql(doc_ids)
    sql = (
        "SELECT u.rowid, bm25(units_fts, ?, 1.0) AS s "
        "FROM units_fts JOIN units u ON u.rowid = units_fts.rowid "
        f"WHERE units_fts MATCH ?{scope} ORDER BY s LIMIT ?"
    )
    rows = store.db.execute(sql, [cfg.context_weight, q, *args, cfg.k_candidates])
    return [(r[0], -r[1]) for r in rows]


def _bm25(store: Store, query: str, doc_ids: list[str] | None, cfg: SearchConfig) -> list[int]:
    return [r for r, _ in _bm25_scored(store, query, doc_ids, cfg)]


def _dense(
    store: Store, query: str, doc_ids: list[str] | None, cfg: SearchConfig, embedder: Embedder
) -> list[int]:
    if doc_ids == []:
        return []
    (qv,) = embedder.embed([query])
    rows = store.vectors_for(doc_ids)
    try:
        import numpy as np

        if not rows:
            return []
        ids = np.array([r[0] for r in rows])
        mat = np.array([r[1] for r in rows], dtype=np.float32)
        sims = mat @ np.array(qv, dtype=np.float32)
        top = np.argsort(-sims)[: cfg.k_candidates]
        return [int(ids[i]) for i in top]
    except ImportError:
        scored = sorted(rows, key=lambda r: -sum(a * b for a, b in zip(r[1], qv, strict=False)))
        return [r[0] for r in scored[: cfg.k_candidates]]


PAGED = (".pdf", ".pptx")  # formats whose pages are real; the rest group "pages" by section


def _place_key(store: Store, units: dict, blocks: dict) -> dict[int, tuple[str, object]]:
    """Where a unit sits, for the per-page cap and the page boost: its page in paged formats, its
    section elsewhere (a Markdown or Word file is mostly one "page", which would allow one result)."""
    paths = store.paths_by_ids({u.doc_id for u in units.values()})
    out: dict[int, tuple[str, object]] = {}
    for r, u in units.items():
        paged = paths.get(u.doc_id, ".pdf").lower().endswith(PAGED)
        section = blocks[u.block_id].section_id
        # No pages and no headings (plain text): every block is its own place.
        out[r] = (u.doc_id, u.page if paged else (section or u.block_id))
    return out


@dataclass
class DocMatch:
    doc_id: str
    score: float  # 0..1, best first
    years: list[int]
    year_match: bool


def route(store: Store, query: str, n: int, year_bonus: float = 1.0) -> list[DocMatch]:
    """Documents most likely meant by a query, from their cards (title, file name, cover, years)."""
    years = query_years(query)
    q = fts_query(" ".join([query, *map(str, years)]))
    if q is None:
        return []
    target = max(years) if years else None
    out = []
    for rank, (doc_id, _bm, doc_years) in enumerate(store.card_matches(q)):
        hit = target is not None and target in doc_years
        out.append(DocMatch(doc_id, 1.0 / (1 + rank) + (year_bonus if hit else 0.0), doc_years, hit))
    out.sort(key=lambda m: -m.score)
    top = out[0].score if out else 1.0
    for m in out:
        m.score = round(m.score / top, 4)
    return out[:n]


def search(
    store: Store,
    query: str,
    doc_ids: list[str] | None = None,
    k: int = 8,
    config: SearchConfig | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
) -> list[Hit]:
    cfg = config or SearchConfig()
    if cfg.vectors and embedder is None:
        raise PdfctxError("vector search needs an embedder (index and search with the same one)")
    if cfg.rerank and reranker is None:
        raise PdfctxError("rerank needs a reranker")

    prior: dict[str, float] = {}
    if doc_ids is None and cfg.route_docs and store.count_documents() > cfg.route_docs:
        routed = route(store, query, cfg.route_docs, cfg.year_bonus)
        if routed and cfg.route_mode == "filter":
            inner = replace(cfg, route_docs=0)
            return search(store, query, [m.doc_id for m in routed], k, inner, embedder, reranker)
        prior = {m.doc_id: m.score for m in routed}

    rankings: list[list[int]] = []
    strength: dict[int, float] = {}
    bm25_query = expand(query) if cfg.glossary else query
    if cfg.bm25:
        scored = _bm25_scored(store, bm25_query, doc_ids, cfg)
        rankings.append([r for r, _ in scored])
        strength.update(scored)
        if prior:  # the routed documents' own best units, which a corpus-wide top-k can miss
            extra = _bm25_scored(store, bm25_query, list(prior), cfg)
            rankings.append([r for r, _ in extra])
            for r, v in extra:
                strength.setdefault(r, v)
    if cfg.vectors and embedder is not None:
        rankings.append(_dense(store, query, doc_ids, cfg, embedder))

    fused: dict[int, float] = {}
    if cfg.fusion == "bm25" and strength and not (cfg.vectors and embedder is not None):
        top = max(strength.values()) or 1.0
        fused = {r: v / top for r, v in strength.items()}
    else:
        for ranking in rankings:
            for rank, rowid in enumerate(ranking):
                fused[rowid] = fused.get(rowid, 0.0) + 1.0 / (60 + rank)
    units = store.units_by_rowid(fused)
    blocks = store.blocks_by_ids({u.block_id for u in units.values()})
    for rowid, u in units.items():
        if blocks[u.block_id].kind == "heading":
            fused[rowid] *= cfg.heading_weight
        if prior:
            fused[rowid] *= 1 + cfg.route_weight * prior.get(u.doc_id, 0.0)
    place = _place_key(store, units, blocks)
    if cfg.page_boost:
        # Small-to-big: a block is stronger evidence when its page has other good matches. Use the best
        # other match (not the sum), so a page full of weak boilerplate matches cannot win.
        by_page: dict[tuple[str, object], list[float]] = {}
        for rowid in units:
            by_page.setdefault(place[rowid], []).append(fused[rowid])
        top2 = {k: sorted(v, reverse=True)[:2] for k, v in by_page.items()}

        def best_other(r: int) -> float:
            best = top2[place[r]]
            return (
                best[1]
                if best[0] == fused[r] and len(best) > 1
                else (best[0] if best[0] != fused[r] else 0.0)
            )

        fused = {r: v + cfg.page_boost * best_other(r) for r, v in fused.items()}
    ordered = sorted(fused, key=lambda r: (-fused[r], r))

    if cfg.rerank and reranker is not None and ordered:
        top = ordered[: cfg.rerank_top]
        texts = [f"{units[r].context}\n{units[r].text}".strip() for r in top]
        scores = reranker.score(query, texts)
        reranked = [r for _, r in sorted(zip(scores, top, strict=True), key=lambda x: -x[0])]
        ordered = reranked + ordered[cfg.rerank_top :]
        for pos, r in enumerate(reranked):
            fused[r] = 1.0 / (1 + pos)

    # Show the most specific match: when a table matched as a whole and one of its rows matched too,
    # return the best-scoring row (same page, far fewer tokens; get_table gives the full table).
    best_row: dict[str, int] = {}
    for r in ordered:
        if units[r].kind == "row":
            best_row.setdefault(units[r].block_id, r)

    hits: list[Hit] = []
    seen_blocks: set[str] = set()
    per_page: dict[tuple[str, object], int] = {}
    for r in ordered:
        u = units[r]
        if u.block_id in seen_blocks:
            continue
        if cfg.per_page_cap is not None and per_page.get(place[r], 0) >= cfg.per_page_cap:
            continue
        per_page[place[r]] = per_page.get(place[r], 0) + 1
        seen_blocks.add(u.block_id)
        score = round(fused[r], 6)
        if u.kind == "table" and u.block_id in best_row:
            u = units[best_row[u.block_id]]
        hits.append(Hit(u.id, u.block_id, u.doc_id, u.kind, score))
        if len(hits) >= k:
            break
    return hits
