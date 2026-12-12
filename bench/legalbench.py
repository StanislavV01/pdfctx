"""LegalBench-RAG retrieval benchmark: character-level precision and recall at k, the official protocol.

    python -m bench.legalbench [--k 1,2,4,8,16,32] [--full]

LegalBench-RAG (Pipitone and Houir Alami, 2024) asks questions over contracts, NDAs, merger agreements
and privacy policies, with the answer marked as character spans in the source text files. A system
returns snippets (file + character span); precision is the share of returned characters inside a
marked span, recall the share of marked characters returned. Its four sub-benchmarks are weighted
equally. Like the authors' default "mini" run, at most 194 questions per sub-benchmark are taken, the
documents chosen by the same seeded order, and only the documents they use form the corpus.

Data (from the authors' download link) goes in $PDFCTX_BENCH_DIR/legalbenchrag with the layout the
authors ship: corpus/<sub-benchmark>/<file>.txt and benchmarks/<sub-benchmark>.json. It is not
redistributed here. No model is involved.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from bench.financebench import BENCH_DIR, RESULTS

SUBSETS = {"contractnli": 0.25, "cuad": 0.25, "maud": 0.25, "privacy_qa": 0.25}
MAX_PER_SUBSET = 194
KS = (1, 2, 4, 8, 16, 32)


@dataclass
class Case:
    subset: str
    query: str
    spans: list[tuple[str, int, int]]  # file path (relative to corpus/), start, end


def data_dir(bench_dir: Path = BENCH_DIR) -> Path:
    return bench_dir / "legalbenchrag"


def load(bench_dir: Path = BENCH_DIR, full: bool = False) -> tuple[list[Case], list[str]]:
    """Tests (capped like the authors' mini run unless full) and the corpus files they use."""
    root = data_dir(bench_dir)
    if not (root / "benchmarks").is_dir():
        raise SystemExit(
            f"LegalBench-RAG data not found in {root}. Download it from the authors' link "
            "(https://github.com/zeroentropy-cc/legalbenchrag) and unpack corpus/ and benchmarks/ there."
        )
    tests: list[Case] = []
    for subset in SUBSETS:
        raw = json.loads((root / "benchmarks" / f"{subset}.json").read_text())["tests"]
        if not full and len(raw) > MAX_PER_SUBSET:
            # The authors' order: a random number seeded by the first snippet's file path.
            def key(t: dict) -> float:
                random.seed(t["snippets"][0]["file_path"])
                return random.random()

            raw = sorted(raw, key=key)[:MAX_PER_SUBSET]
        for t in raw:
            spans = [(s["file_path"], int(s["span"][0]), int(s["span"][1])) for s in t["snippets"]]
            tests.append(Case(subset, t["query"], spans))
    files = sorted({f for t in tests for f, _, _ in t.spans})
    return tests, files


def paragraph_spans(text: str) -> list[tuple[int, int]]:
    """Character spans of the paragraphs pdfctx makes from a text file (runs of non-blank lines),
    in the same order as its blocks."""
    spans: list[tuple[int, int]] = []
    start = end = None
    pos = 0
    for line in text.split("\n"):
        line_end = pos + len(line)
        if line.strip():
            if start is None:
                start = pos + (len(line) - len(line.lstrip()))
            end = pos + len(line.rstrip())
        elif start is not None:
            spans.append((start, end))
            start = None
        pos = line_end + 1
    if start is not None:
        spans.append((start, end))
    return spans


def overlap(a: tuple[str, int, int], b: tuple[str, int, int]) -> int:
    if a[0] != b[0]:
        return 0
    return max(0, min(a[2], b[2]) - max(a[1], b[1]))


def precision_recall(
    retrieved: list[tuple[str, int, int]], truth: list[tuple[str, int, int]]
) -> tuple[float, float]:
    hit = sum(overlap(r, t) for r in retrieved for t in truth)
    got = sum(r[2] - r[1] for r in retrieved)
    want = sum(t[2] - t[1] for t in truth)
    return (hit / got if got else 0.0), (hit / want if want else 0.0)


def weighted(values: list[float], tests: list[Case]) -> float:
    """The authors' average: each sub-benchmark weighs a quarter, whatever its size."""
    counts = {s: sum(1 for t in tests if t.subset == s) for s in SUBSETS}
    total = sum(SUBSETS[t.subset] / counts[t.subset] for t in tests)
    return sum(v * SUBSETS[t.subset] / counts[t.subset] for v, t in zip(values, tests, strict=True)) / total


def run(ks: tuple[int, ...] = KS, full: bool = False, bench_dir: Path = BENCH_DIR) -> dict:
    from pdfctx.indexer import IndexOptions, doc_id_for, index_paths
    from pdfctx.search import SearchConfig, search
    from pdfctx.store import Store

    tests, files = load(bench_dir, full)
    root = data_dir(bench_dir)
    work = bench_dir / "indexes" / "legalbenchrag"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    store = Store(work / "index.db")
    paths = [root / "corpus" / f for f in files]
    t0 = time.time()
    index_paths(store, paths, IndexOptions(contextual=True, table_rows=True))
    prepare_s = time.time() - t0

    rel = {doc_id_for(root / "corpus" / f): f for f in files}
    spans = {
        f: paragraph_spans((root / "corpus" / f).read_text(encoding="utf-8", errors="replace")) for f in files
    }
    # Legal questions are not about years or finance terms; cards still route among the documents.
    cfg = SearchConfig(glossary=False)
    per_k: dict[int, tuple[list[float], list[float]]] = {k: ([], []) for k in ks}
    latencies = []
    for t in tests:
        s = time.perf_counter()
        hits = search(store, t.query, k=max(ks), config=cfg)
        latencies.append((time.perf_counter() - s) * 1000)
        retrieved = []
        for h in hits:
            f = rel[h.doc_id]
            idx = int(h.block_id.rsplit(":b", 1)[1])
            if idx < len(spans[f]):
                retrieved.append((f, *spans[f][idx]))
        for k in ks:
            p, r = precision_recall(retrieved[:k], t.spans)
            per_k[k][0].append(p)
            per_k[k][1].append(r)
    report = {
        "benchmark": "legalbenchrag" + ("" if full else "-mini"),
        "system": "pdfctx",
        "questions": len(tests),
        "documents": len(files),
        "metrics": {
            **{f"precision@{k}": round(weighted(per_k[k][0], tests), 4) for k in ks},
            **{f"recall@{k}": round(weighted(per_k[k][1], tests), 4) for k in ks},
            "latency_p50_ms": round(sorted(latencies)[len(latencies) // 2], 1),
        },
        "by_subset": {
            s: {
                f"recall@{k}": round(
                    sum(r for r, t in zip(per_k[k][1], tests, strict=True) if t.subset == s)
                    / max(1, sum(t.subset == s for t in tests)),
                    4,
                )
                for k in ks
            }
            for s in SUBSETS
        },
        "prepare_s": round(prepare_s, 1),
        "date": datetime.now(UTC).date().isoformat(),
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{report['benchmark']}-pdfctx.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report["metrics"], indent=1), file=sys.stderr)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--k", default=",".join(map(str, KS)))
    ap.add_argument("--full", action="store_true", help="every question, not the authors' mini sample")
    args = ap.parse_args(argv)
    run(tuple(int(x) for x in args.k.split(",")), args.full)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
