"""Why FinanceBench questions miss, and where search time goes.

    python -m bench.diagnose [--split tune] [--out bench/results/diagnose-tune.json]

For every question it searches in corpus scope (all filings) and in doc scope (the right filing only),
with tracing on, and puts each one in a single bucket, checked in this order:

- hit            evidence page in the corpus top 10
- extraction     the evidence page has no indexed text, or the evidence's numbers are not in it
- in_doc_rank    even searching only the right filing, the page is outside the top 10
- routing        the right filing is not among the routed documents
- corpus_rank    routed, and found in doc scope, but other filings outrank it

It also reports stage timings (p50/p95) for both scopes. No model is involved. The saved report keeps
question ids, not question text (FinanceBench is CC BY-NC and is not redistributed here).
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

from bench.financebench import BENCH_DIR, RESULTS, ensure_data, hit_rank, load, select
from bench.systems import make_system
from pdfctx.search import route, search
from pdfctx.trace import Trace

_NUM = re.compile(r"\d[\d,]*\.?\d*")


def numbers(text: str) -> set[str]:
    """Numbers of 3+ digits in a text, commas dropped: what extraction must keep for the page to match."""
    out = set()
    for m in _NUM.findall(text):
        n = m.replace(",", "").rstrip(".")
        if len(n.replace(".", "")) >= 3:
            out.add(n)
    return out


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, round(p * (len(s) - 1)))]


def run(split: str, system_name: str, out: Path | None) -> dict:
    ensure_data(BENCH_DIR)
    every = load(BENCH_DIR)
    questions = select(every, split)
    pdfs = sorted({BENCH_DIR / "pdfs" / f"{q.doc_name}.pdf" for q in every})
    system = make_system(system_name, BENCH_DIR)
    system.prepare(pdfs)
    store, cfg = system.store, system.config
    from pdfctx.indexer import doc_id_for

    ids = {p.stem: doc_id_for(p) for p in pdfs}
    names = {v: k for k, v in ids.items()}

    cache: dict[str, list] = {}

    def blocks_of(doc_id: str) -> list:
        if doc_id not in cache:
            cache[doc_id] = store.blocks_for(doc_id)
        return cache[doc_id]

    rows, timings = [], {"corpus": [], "doc": []}
    for q in questions:
        gold_doc = ids[q.doc_name]
        tr_c = Trace()
        passages = system.retrieve_traced(q.question, None, 10, tr_c)
        timings["corpus"].append(tr_c.stages | {"total": tr_c.total_ms})
        r_corpus = hit_rank(q, passages)

        tr_d = Trace()
        passages_doc = system.retrieve_traced(q.question, q.doc_name, 10, tr_d)
        timings["doc"].append(tr_d.stages | {"total": tr_d.total_ms})
        r_doc = hit_rank(q, passages_doc)

        cards = route(store, q.question, 84, cfg.year_bonus)
        card_rank = next((i + 1 for i, m in enumerate(cards) if m.doc_id == gold_doc), None)
        routed = card_rank is not None and card_rank <= cfg.route_docs

        # Deep rank in doc scope: where the page lands among the top 100.
        deep = search(store, q.question, [gold_doc], k=100, config=cfg)
        deep_pages = [store.get_block(h.block_id).page for h in deep]
        gold_pages = {p for d, p in q.evidence if d == q.doc_name}
        deep_rank = next((i + 1 for i, p in enumerate(deep_pages) if p in gold_pages), None)

        page_text = " ".join(b.text for b in blocks_of(gold_doc) if b.page in gold_pages)
        want = set().union(*(numbers(t) for t in q.evidence_texts)) if q.evidence_texts else set()
        have = numbers(page_text)
        kept = len(want & have) / len(want) if want else 1.0

        if r_corpus and r_corpus <= 10:
            bucket = "hit"
        elif not page_text.strip() or kept < 0.5:
            bucket = "extraction"
        elif not (r_doc and r_doc <= 10):
            bucket = "in_doc_rank"
        elif not routed:
            bucket = "routing"
        else:
            bucket = "corpus_rank"
        top_docs = [names.get(m.doc_id, m.doc_id) for m in cards[:3]]
        rows.append(
            {
                "id": q.id,
                "kind": q.kind,
                "doc": q.doc_name,
                "bucket": bucket,
                "rank_corpus": r_corpus,
                "rank_doc": r_doc,
                "rank_doc_deep": deep_rank,
                "card_rank": card_rank,
                "routed_to": top_docs,
                "evidence_pages": sorted(gold_pages),
                "top_pages_doc": deep_pages[:5],
                "numbers_kept": round(kept, 2),
                "page_chars": len(page_text),
            }
        )

    def summary(ts: list[dict]) -> dict:
        keys = sorted({k for t in ts for k in t})
        return {
            k: {
                "p50": round(pct([t.get(k, 0.0) for t in ts], 0.5), 1),
                "p95": round(pct([t.get(k, 0.0) for t in ts], 0.95), 1),
            }
            for k in keys
        }

    buckets = Counter(r["bucket"] for r in rows)
    report = {
        "split": split,
        "system": system.name,
        "questions": len(rows),
        "buckets": dict(buckets.most_common()),
        "card_rank": {
            "top1": sum(1 for r in rows if r["card_rank"] == 1) / len(rows),
            "top3": sum(1 for r in rows if r["card_rank"] and r["card_rank"] <= 3) / len(rows),
            "top10": sum(1 for r in rows if r["card_rank"] and r["card_rank"] <= 10) / len(rows),
            "median": statistics.median([r["card_rank"] or 99 for r in rows]),
        },
        "doc_deep_rank": {
            "in_top10": sum(1 for r in rows if r["rank_doc_deep"] and r["rank_doc_deep"] <= 10) / len(rows),
            "in_top30": sum(1 for r in rows if r["rank_doc_deep"] and r["rank_doc_deep"] <= 30) / len(rows),
            "in_top100": sum(1 for r in rows if r["rank_doc_deep"]) / len(rows),
        },
        "timing_ms": {"corpus": summary(timings["corpus"]), "doc": summary(timings["doc"])},
        "per_question": rows,
    }
    if out:
        out.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "per_question"}, indent=1), file=sys.stderr)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", default="tune", choices=["all", "tune", "test"])
    ap.add_argument("--system", default="pdfctx-glossary")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    out = args.out or RESULTS / f"diagnose-{args.split}.json"
    run(args.split, args.system, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
