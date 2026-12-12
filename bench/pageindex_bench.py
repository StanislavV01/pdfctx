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

from bench.agent import GRADE_LENIENT, grade
from bench.answers import _DEFAULTS, GRADE_SYSTEM, final_answer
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


def run(
    split: str, limit: int | None, workers: int, index_model: str, chat_model: str, grader_model: str
) -> dict:
    from pageindex import PageIndexClient

    from pdfctx.reading import llm_from_env

    ensure_data(BENCH_DIR)
    questions = select(load(BENCH_DIR), split)
    questions = questions[:limit] if limit else questions
    storage = BENCH_DIR / "pageindex"
    storage.mkdir(parents=True, exist_ok=True)
    client = PageIndexClient(index={"model": index_model, "storage_path": str(storage)}, chat=chat_model)
    ids_file = storage / "doc_ids.json"
    ids = json.loads(ids_file.read_text()) if ids_file.exists() else {}
    t0 = time.time()
    for name in sorted({q.doc_name for q in questions}):
        if name not in ids:
            print(f"indexing {name}…", file=sys.stderr)
            ids[name] = _doc_id(client.submit_document(str(BENCH_DIR / "pdfs" / f"{name}.pdf")))
            ids_file.write_text(json.dumps(ids, indent=1))
    index_s = time.time() - t0
    grader = llm_from_env(grader_model)

    def one(q):
        t = time.perf_counter()
        try:
            answer, error = _text(client.chat(q.question, doc_id=ids[q.doc_name])), None
        except Exception as e:
            answer, error = "", str(e)[:300]
        seconds = time.perf_counter() - t
        strict, why_s = grade(
            grader, GRADE_SYSTEM, q.answer, q.question, final_answer(answer) or answer[-3000:]
        )
        lenient, why_l = grade(grader, GRADE_LENIENT, q.answer, q.question, answer[-3000:])
        row = {
            "id": q.id,
            "kind": q.kind,
            "strict": strict,
            "lenient": lenient or strict,
            "why_strict": why_s,
            "why_lenient": why_l,
            "answer": answer[-1500:],
            "seconds": round(seconds, 1),
        }
        return row | ({"error": error} if error else {})

    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(one, questions))
    n = len(rows) or 1
    report = {
        "system": "pageindex",
        "scope": "doc",
        "split": split,
        "questions": len(rows),
        "metrics": {
            "accuracy_strict": round(sum(r["strict"] for r in rows) / n, 4),
            "accuracy_lenient": round(sum(r["lenient"] for r in rows) / n, 4),
            "latency_p50_s": round(statistics.median(r["seconds"] for r in rows), 1),
            "errors": sum(1 for r in rows if "error" in r),
            "index_seconds": round(index_s),
        },
        "pageindex_version": metadata.version("pageindex"),
        "index_model": index_model,
        "chat_model": chat_model,
        "grader_model": grader_model,
        "date": datetime.now(UTC).date().isoformat(),
        "per_question": rows,
    }
    suffix = "" if split == "all" else f"-{split}"
    (RESULTS / f"pageindex{suffix}.json").write_text(json.dumps(report, indent=1) + "\n")
    print(f"pageindex: {report['metrics']}", file=sys.stderr)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", default="test", choices=["all", "tune", "test"])
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--index-model", default=os.environ.get("PAGEINDEX_INDEX_MODEL", "gpt-6-luna"))
    ap.add_argument("--chat-model", default=os.environ.get("PDFCTX_AGENT_MODEL", _DEFAULTS["openai"][0]))
    ap.add_argument("--grader", default=os.environ.get("PDFCTX_GRADER_MODEL", _DEFAULTS["openai"][1]))
    args = ap.parse_args(argv)
    run(args.split, args.limit, args.workers, args.index_model, args.chat_model, args.grader)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
