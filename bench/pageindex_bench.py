"""Head-to-head: open-source PageIndex (VectifyAI) on the same FinanceBench questions, models and graders.

    pip install pageindex
    python -m bench.pageindex_bench --split test

PageIndex is told the filing (doc_id), as in its own quick start; compare with
`python -m bench.agent --scope doc`. It indexes each filing with its index model and answers with its
chat model; both default to the models the agent benchmark uses. Index files are cached in
$PDFCTX_BENCH_DIR/pageindex so a rerun only pays for questions. Results go to
bench/results/pageindex[-split].json, graded strictly and leniently exactly as bench/agent.py does.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from importlib import metadata

from bench.agent import grade_both, sample
from bench.answers import _DEFAULTS
from bench.costs import Ledger
from bench.financebench import BENCH_DIR, RESULTS, ensure_data, load, select


def _text(out) -> str:
    if isinstance(out, str):
        return out
    if isinstance(out, dict):
        for k in ("answer", "content", "text", "response", "output"):
            if isinstance(out.get(k), str):
                return out[k]
    return str(out)


def _doc_id(out) -> str:
    if isinstance(out, dict):
        return out.get("doc_id") or out.get("id")
    return str(out)


def install_usage_hooks(ledger: Ledger) -> None:
    """Count PageIndex's own model calls: indexing goes through LiteLLM, chat through the OpenAI SDK."""
    try:
        import litellm

        def on_success(kwargs, response, start, end):
            u = getattr(response, "usage", None)
            if u is not None:
                ledger.add(
                    "pageindex-index", getattr(u, "prompt_tokens", 0), getattr(u, "completion_tokens", 0)
                )

        litellm.success_callback = [*litellm.success_callback, on_success]
    except ImportError:
        pass
    try:
        from openai.resources import responses as r_mod
        from openai.resources.chat import completions as c_mod
    except ImportError:
        return

    def record(resp):
        u = getattr(resp, "usage", None)
        if u is not None:
            i = getattr(u, "input_tokens", None) or getattr(u, "prompt_tokens", 0)
            o = getattr(u, "output_tokens", None) or getattr(u, "completion_tokens", 0)
            ledger.add("pageindex-chat", i, o)
        return resp

    for cls in (r_mod.Responses, c_mod.Completions):
        orig = cls.create
        cls.create = lambda self, *a, _o=orig, **k: record(_o(self, *a, **k))
    for cls in (r_mod.AsyncResponses, c_mod.AsyncCompletions):
        orig = cls.create

        async def acreate(self, *a, _o=orig, **k):
            return record(await _o(self, *a, **k))

        cls.create = acreate


def run(
    split: str,
    limit: int | None,
    workers: int,
    index_model: str,
    chat_model: str,
    grader_model: str,
    n_sample: int | None = None,
    budget: int | None = None,
    allow_index: bool = False,
) -> dict:
    from pageindex import PageIndexClient

    from bench.costs import BudgetSpent

    ensure_data(BENCH_DIR)
    questions = sample(select(load(BENCH_DIR), split), n_sample)
    questions = questions[:limit] if limit else questions
    ledger = Ledger(budget)
    install_usage_hooks(ledger)
    storage = BENCH_DIR / "pageindex"
    storage.mkdir(parents=True, exist_ok=True)
    client = PageIndexClient(index={"model": index_model, "storage_path": str(storage)}, chat=chat_model)
    ids_file = storage / "doc_ids.json"
    ids = json.loads(ids_file.read_text()) if ids_file.exists() else {}
    t0 = time.time()
    missing = sorted({q.doc_name for q in questions} - set(ids))
    if missing and not allow_index:
        raise SystemExit(
            f"{len(missing)} filings are not indexed yet ({', '.join(missing[:3])}…). Indexing runs a model "
            "over every page and costs millions of tokens; pass --allow-index to pay for it."
        )
    for name in missing:
        if name not in ids:
            print(f"indexing {name}…", file=sys.stderr)
            ids[name] = _doc_id(client.submit_document(str(BENCH_DIR / "pdfs" / f"{name}.pdf")))
            ids_file.write_text(json.dumps(ids, indent=1))
    index_s = time.time() - t0
    index_tokens = ledger.summary()["by_part"].get("pageindex-index", {})

    def one(q):
        try:
            ledger.check()
        except BudgetSpent:
            return {"id": q.id, "kind": q.kind, "skipped": True}
        t = time.perf_counter()
        try:
            answer, error = _text(client.chat(q.question, doc_id=ids[q.doc_name])), None
        except Exception as e:
            answer, error = "", str(e)[:300]
        seconds = time.perf_counter() - t
        if error and "credit" in error:
            return {"id": q.id, "kind": q.kind, "skipped": True, "error": error}
        verdict = grade_both(grader_model, q.question, q.answer, answer, ledger)
        row = {"id": q.id, "kind": q.kind, **verdict, "answer": answer[-1500:], "seconds": round(seconds, 1)}
        return row | ({"error": error} if error else {})

    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(one, questions))
    done = [r for r in rows if not r.get("skipped")]
    n = len(done) or 1
    report = {
        "system": "pageindex",
        "scope": "doc",
        "split": split,
        "questions": len(rows),
        "metrics": {
            "answered": len(done),
            "accuracy_strict": round(sum(r["strict"] for r in done) / n, 4),
            "accuracy_lenient": round(sum(r["lenient"] for r in done) / n, 4),
            "latency_p50_s": round(statistics.median(r["seconds"] for r in done), 1) if done else 0,
            "errors": sum(1 for r in done if "error" in r),
            "index_seconds": round(index_s),
            "index_tokens_this_run": index_tokens,
        },
        "tokens_this_run": ledger.summary(),
        "pageindex_version": metadata.version("pageindex"),
        "index_model": index_model,
        "chat_model": chat_model,
        "grader_model": grader_model,
        "date": datetime.now(UTC).date().isoformat(),
        "per_question": rows,
    }
    suffix = ("" if split == "all" else f"-{split}") + (f"-s{n_sample}" if n_sample else "")
    (RESULTS / f"pageindex{suffix}.json").write_text(json.dumps(report, indent=1) + "\n")
    print(f"pageindex: {report['metrics']}", file=sys.stderr)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", default="test", choices=["all", "tune", "test"])
    ap.add_argument("--limit", type=int)
    ap.add_argument("--sample", type=int, help="a fixed stratified subset of this many questions")
    ap.add_argument("--budget-tokens", type=int)
    ap.add_argument("--allow-index", action="store_true", help="pay to index filings not cached yet")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--index-model", default=os.environ.get("PAGEINDEX_INDEX_MODEL", "gpt-6-luna"))
    ap.add_argument("--chat-model", default=os.environ.get("PDFCTX_AGENT_MODEL", _DEFAULTS["openai"][0]))
    ap.add_argument("--grader", default=os.environ.get("PDFCTX_GRADER_MODEL", _DEFAULTS["openai"][1]))
    args = ap.parse_args(argv)
    run(
        args.split,
        args.limit,
        args.workers,
        args.index_model,
        args.chat_model,
        args.grader,
        args.sample,
        args.budget_tokens,
        args.allow_index,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
