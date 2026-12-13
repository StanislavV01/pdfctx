"""The façade every interface (MCP, REST, CLI) calls. Every tool call is written to the audit log."""

from __future__ import annotations

import csv
import dataclasses
import io
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from . import context as ctx
from . import metrics as metrics_mod
from . import reading
from .embed import Embedder, Reranker
from .errors import PdfctxError
from .indexer import IndexOptions, IndexReport, expand, index_paths
from .search import SearchConfig, route, search
from .store import Store


def _check(name: str, value: int, lo: int, hi: int) -> None:
    if not isinstance(value, int) or not lo <= value <= hi:
        raise PdfctxError(f"{name} must be an integer between {lo} and {hi}")


INLINE_TABLE_TOKENS = 900  # tables up to this size come with their row hits
PAGE_TEXT_CHARS = 7200  # about 1,800 tokens of page text per expanded result
STATEMENT_PAGE_CHARS = 12000  # a balance sheet or income statement page, read whole


class Library:
    def __init__(
        self,
        db_path: Path | str,
        roots: list[Path] | None = None,
        options: IndexOptions | None = None,
        config: SearchConfig | None = None,
        reranker: Reranker | None = None,
        client: str = "local",
        refresh_interval: float = 2.0,
        llm: reading.LLM | None = None,
    ):
        self.store = Store(db_path)
        self.roots = [Path(r) for r in roots or []]
        self.options = options or IndexOptions()
        self.config = config or SearchConfig(
            vectors=self.options.embedder is not None, rerank=reranker is not None
        )
        self.reranker = reranker
        self.client = client
        self.refresh_interval = refresh_interval
        self.llm = llm  # for ask_document; None = agent-driven reading only (plan_read + read_chunk)
        self._lock = threading.RLock()
        self._last_refresh = 0.0
        self._fingerprint: tuple | None = None
        # Set by servers that other machines can reach: report files relative to their folder, not as
        # absolute server paths. Extra folders (such as the upload folder) count as roots for display only.
        self.hide_paths = False
        self.display_roots: list[Path] = []
        if self.roots:
            self.refresh(force=True)

    @property
    def embedder(self) -> Embedder | None:
        return self.options.embedder

    def display_path(self, path: str) -> str:
        if not self.hide_paths:
            return path
        p = Path(path).resolve()
        for root in [*self.roots, *self.display_roots]:
            r = Path(root).resolve()
            if r == p:
                return p.name
            if r in p.parents:
                return f"{r.name}/{p.relative_to(r).as_posix()}"
        return p.name

    def close(self) -> None:
        self.store.close()

    # -- indexing -----------------------------------------------------------------------------

    def refresh(self, force: bool = False) -> IndexReport | None:
        """Re-index roots when files were added, changed or removed (checked at most every interval).

        If another thread is already re-indexing, return at once: callers search the index as it is and
        see the new files on a later call, instead of waiting for a large file to finish.
        """
        if not self._lock.acquire(blocking=force):
            return None
        try:
            now = time.monotonic()
            if not force and now - self._last_refresh < self.refresh_interval:
                return None
            self._last_refresh = now
            files = expand(self.roots)
            fingerprint = tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in files if f.exists())
            if not force and fingerprint == self._fingerprint:
                return None
            self._fingerprint = fingerprint
            return index_paths(self.store, self.roots, self.options)
        finally:
            self._lock.release()

    def index(self, paths: list[Path]) -> IndexReport:
        with self._lock:
            return index_paths(self.store, paths, self.options)

    def _audit(self, tool: str, args: dict, block_ids: list[str], doc_ids: list[str]) -> None:
        ts = datetime.now(UTC).isoformat(timespec="milliseconds")
        self.store.append_audit(ts, self.client, tool, args, block_ids, sorted(set(doc_ids)))

    # -- tools --------------------------------------------------------------------------------

    def list_documents(self) -> dict:
        self.refresh()
        docs = [
            {
                "id": d.id,
                "title": d.title,
                "file": self.display_path(d.path),
                "pages": d.pages,
                "status": d.status,
                **({"error": d.error} if d.error else {}),
            }
            for d in self.store.list_documents()
        ]
        self._audit("list_documents", {}, [], [d["id"] for d in docs])
        return {"documents": docs}

    def outline(self, doc_id: str, max_depth: int = 3) -> dict:
        self.refresh()
        _check("max_depth", max_depth, 1, 10)
        doc = self.store.get_document(doc_id)
        nodes = {
            s.id: {
                "id": s.id,
                "title": s.title,
                "level": s.level,
                "page": s.page,
                "children": [],
                "_parent": s.parent_id,
            }
            for s in self.store.sections_for(doc_id)
        }
        roots: list[dict] = []
        for node in nodes.values():
            parent = node.pop("_parent")
            (nodes[parent]["children"] if parent in nodes else roots).append(node)

        def prune(items: list[dict], depth: int) -> None:
            for it in items:
                if depth >= max_depth:
                    it["children"] = []
                else:
                    prune(it["children"], depth + 1)

        prune(roots, 1)
        self._audit("outline", {"doc_id": doc_id, "max_depth": max_depth}, [], [doc_id])
        return {"doc_id": doc.id, "title": doc.title, "pages": doc.pages, "sections": roots}

    def read_section(self, section_id: str, max_tokens: int = 2000) -> dict:
        self.refresh()
        _check("max_tokens", max_tokens, 100, 20000)
        out = ctx.render_section(self.store, section_id, max_tokens)
        self._audit(
            "read_section",
            {"section_id": section_id, "max_tokens": max_tokens},
            [b["block_id"] for b in out["blocks"]],
            [out["section"]["doc_id"]],
        )
        return out

    def plan_read(self, doc_id: str, question: str | None = None, chunk_tokens: int = 6000) -> dict:
        """Split a document into section-aligned chunks for reading it whole, ranked against a question."""
        self.refresh()
        out = reading.plan_read(self.store, doc_id, chunk_tokens, question)
        self._audit(
            "plan_read", {"doc_id": doc_id, "question": question, "chunk_tokens": chunk_tokens}, [], [doc_id]
        )
        return out

    def read_chunk(self, chunk_id: str) -> dict:
        self.refresh()
        out = reading.read_chunk(self.store, chunk_id)
        self._audit(
            "read_chunk", {"chunk_id": chunk_id}, [b["block_id"] for b in out["blocks"]], [out["doc_id"]]
        )
        return out

    def ask_document(self, doc_id: str, question: str, chunk_tokens: int = 8000) -> dict:
        """Read a whole document with the configured model, chunk by chunk, and merge an answer."""
        if self.llm is None:
            raise PdfctxError(
                "ask_document needs a model (set ANTHROPIC_API_KEY or OPENAI_API_KEY); "
                "without one, use plan_read and read_chunk"
            )
        self.refresh()
        out = reading.ask_document(self.store, doc_id, question, self.llm, chunk_tokens)
        self._audit(
            "ask_document",
            {"doc_id": doc_id, "question": question},
            [c["block_id"] for c in out["citations"]],
            [doc_id],
        )
        return out

    def find_documents(self, query: str, k: int = 5) -> dict:
        """Documents a question is most likely about, from their cards (title, file name, cover page,
        top-level sections, the years they cover). Best first; scores are relative to the best."""
        self.refresh()
        if not isinstance(query, str) or not query.strip():
            raise PdfctxError("query must be a non-empty string")
        _check("k", k, 1, 50)
        matches = route(self.store, query, k, self.config.year_bonus, self.config.name_bonus)
        docs = []
        for m in matches:
            d = self.store.get_document(m.doc_id)
            card = self.store.card_for(m.doc_id)
            cover = card[0].split("\n", 2)[-1][:300] if card else ""
            docs.append(
                {
                    "doc_id": d.id,
                    "title": d.title,
                    "file": self.display_path(d.path),
                    "pages": d.pages,
                    "years": m.years,
                    "year_match": m.year_match,
                    "score": m.score,
                    "cover": cover,
                }
            )
        self._audit("find_documents", {"query": query, "k": k}, [], [x["doc_id"] for x in docs])
        return {"documents": docs}

    def _search(self, query: str, doc_ids: list[str] | None, k: int, per_page_cap: int | None = None):
        if not isinstance(query, str) or not query.strip():
            raise PdfctxError("query must be a non-empty string")
        if doc_ids is not None:
            for d in doc_ids:
                self.store.get_document(d)
        return search(
            self.store,
            query,
            doc_ids=doc_ids,
            k=k,
            config=self.config
            if per_page_cap is None
            else dataclasses.replace(self.config, per_page_cap=per_page_cap),
            embedder=self.embedder,
            reranker=self.reranker,
        )

    def _pages_to_expand(self, query: str, hits, blocks, n: int) -> dict[tuple[str, int], int]:
        """{(doc_id, page): characters} for the pages whose whole text a search returns. A page holding
        the statement a line-item question asks about comes first (with a larger allowance: a balance
        sheet must be read whole), then the best-ranked pages."""
        if n <= 0 or not hits:
            return {}
        from .search import _statement_pages
        from .statements import query_kinds

        order = [(blocks[h.block_id].doc_id, blocks[h.block_id].page) for h in hits]
        wanted = query_kinds(query)
        chosen: dict[tuple[str, int], int] = {}
        if wanted:
            kinds = _statement_pages(self.store, {d for d, _ in order})
            for d, p in order:
                if len(chosen) < n and (d, p) not in chosen and kinds[d].get(p, set()) & wanted:
                    chosen[(d, p)] = STATEMENT_PAGE_CHARS
        for place in order:
            if len(chosen) >= n:
                break
            chosen.setdefault(place, PAGE_TEXT_CHARS)
        return chosen

    def search(self, query: str, doc_ids: list[str] | None = None, k: int = 8, expand_pages: int = 3) -> dict:
        """Best blocks for a query. Up to `expand_pages` result pages also come with their whole text
        (page_text), the statement a line-item question asks about first, so a balance sheet or a list
        is read complete instead of row by row."""
        self.refresh()
        _check("k", k, 1, 50)
        _check("expand_pages", expand_pages, 0, 5)
        hits = self._search(query, doc_ids, k)
        blocks = self.store.blocks_by_ids(h.block_id for h in hits)
        expand = self._pages_to_expand(query, hits, blocks, expand_pages)
        results = []
        inlined: set[str] = set()
        for h in hits:
            b = blocks[h.block_id]
            results.append(
                {
                    "block_id": b.id,
                    "unit_id": h.unit_id,
                    "doc_id": b.doc_id,
                    "kind": b.kind,
                    "match": h.unit_kind,
                    "page": b.page,
                    "bbox": list(b.bbox),
                    "section_path": ctx.section_path(self.store, b.section_id),
                    "text": ctx.hit_text(self.store, h, b),
                    "score": h.score,
                }
            )
            place = (b.doc_id, b.page)
            if place in expand:
                limit = expand.pop(place)
                text = "\n\n".join(x.text for x in self.store.blocks_on_page(b.doc_id, b.page))
                results[-1]["page_text"] = text[:limit] + ("…" if len(text) > limit else "")
                continue
            # A row hit carries its whole table when the table is small, so an agent can read the
            # neighbouring rows and years without a get_table round trip (the first hit per table only).
            if h.unit_kind == "row" and b.tokens <= INLINE_TABLE_TOKENS and b.id not in inlined:
                inlined.add(b.id)
                results[-1]["table"] = b.text
        self._audit(
            "search",
            {"query": query, "doc_ids": doc_ids, "k": k},
            [r["block_id"] for r in results],
            [r["doc_id"] for r in results],
        )
        return {"query": query, "results": results}

    def get_table(self, table_id: str, format: str = "markdown") -> dict:
        self.refresh()
        if format not in ("markdown", "csv"):
            raise PdfctxError("format must be 'markdown' or 'csv'")
        b = self.store.get_block(table_id)
        if b.kind != "table":
            raise PdfctxError(f"block '{table_id}' is not a table")
        if format == "csv":
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(["", *(b.header or [])])
            w.writerows(b.rows or [])
            table = buf.getvalue()
        else:
            table = b.text
        self._audit("get_table", {"table_id": table_id, "format": format}, [b.id], [b.doc_id])
        return {
            "table_id": b.id,
            "page": b.page,
            "caption": b.caption,
            "lead_in": b.lead_in,
            "format": format,
            "table": table,
        }

    def extract_metrics(
        self, metrics: list[str], years: list[int] | None = None, doc_ids: list[str] | None = None
    ) -> dict:
        self.refresh()
        if not isinstance(metrics, list) or not 1 <= len(metrics) <= 30:
            raise PdfctxError("metrics must be a list of 1 to 30 names")
        if years is not None and (not isinstance(years, list) or len(years) > 20):
            raise PdfctxError("years must be a list of at most 20 years")
        out = metrics_mod.extract(self.store, metrics, years, doc_ids)
        self._audit(
            "extract_metrics",
            {"metrics": metrics, "years": years, "doc_ids": doc_ids},
            [v["block_id"] for v in out["values"]],
            [v["doc_id"] for v in out["values"]],
        )
        return out

    def cite(self, block_id: str) -> dict:
        self.refresh()
        out = ctx.cite(self.store, block_id)
        out["file"] = self.display_path(out["file"])
        self._audit("cite", {"block_id": block_id}, [block_id], [out["doc_id"]])
        return out

    def context_pack(self, query: str, budget_tokens: int = 4000, doc_ids: list[str] | None = None) -> dict:
        self.refresh()
        _check("budget_tokens", budget_tokens, 200, 50000)
        # A pack may use several blocks from one page (a table row and the paragraph explaining it).
        hits = self._search(query, doc_ids, k=50, per_page_cap=3)
        pack = ctx.context_pack(self.store, hits, budget_tokens)
        block_ids = [b["block_id"] for s in pack["sections"] for b in s["blocks"]]
        self._audit(
            "context_pack",
            {"query": query, "budget_tokens": budget_tokens, "doc_ids": doc_ids},
            block_ids,
            [s["doc_id"] for s in pack["sections"]],
        )
        return {"query": query, **pack}

    def audit(self, limit: int = 50) -> list[dict]:
        _check("limit", limit, 1, 10000)
        return [
            {
                "id": r.id,
                "ts": r.ts,
                "client": r.client,
                "tool": r.tool,
                "args": r.args,
                "block_ids": r.block_ids,
                "doc_ids": r.doc_ids,
            }
            for r in self.store.audit(limit)
        ]
