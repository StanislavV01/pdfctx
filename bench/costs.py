"""Cost control for paid benchmark runs: a token ledger with a hard budget, and an answer cache.

Every model call made by a benchmark goes through Ledger.add(), so the totals in a results file match
the provider's usage page. When the run's budget is spent, Ledger.check() raises BudgetSpent and the
runner stops starting new questions; finished answers are kept.

The cache stores each graded answer under a key made of the system, its settings, the question id and a
hash of the code that produced it, so a re-run after an unrelated change, or after a run that stopped on
budget or credits, only pays for questions it has not answered yet.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path


class BudgetSpent(RuntimeError):
    pass


class Ledger:
    def __init__(self, budget_tokens: int | None = None):
        self.budget = budget_tokens
        self.by_part: dict[str, dict[str, int]] = {}
        self._lock = threading.Lock()

    def add(self, part: str, input_tokens: int = 0, output_tokens: int = 0) -> None:
        with self._lock:
            row = self.by_part.setdefault(part, {"input": 0, "output": 0, "calls": 0})
            row["input"] += int(input_tokens or 0)
            row["output"] += int(output_tokens or 0)
            row["calls"] += 1

    @property
    def total(self) -> int:
        with self._lock:
            return sum(r["input"] + r["output"] for r in self.by_part.values())

    def check(self) -> None:
        if self.budget is not None and self.total >= self.budget:
            raise BudgetSpent(f"token budget of {self.budget:,} spent ({self.total:,})")

    def summary(self) -> dict:
        with self._lock:
            parts = {k: dict(v) for k, v in self.by_part.items()}
        return {
            "total_tokens": sum(r["input"] + r["output"] for r in parts.values()),
            "by_part": parts,
            "budget_tokens": self.budget,
        }


def code_hash(*paths: Path) -> str:
    """Hash of the files that decide an answer (pdfctx sources and the runner), for cache keys."""
    h = hashlib.sha256()
    for root in paths:
        files = sorted(root.rglob("*.py")) if root.is_dir() else [root]
        for f in files:
            h.update(f.as_posix().encode())
            # A version bump alone must not invalidate cached answers (it re-paid 67 answers once).
            text = b"\n".join(
                line for line in f.read_bytes().splitlines() if not line.lstrip().startswith(b"__version__")
            )
            h.update(text)
    return h.hexdigest()[:12]


class AnswerCache:
    """JSON lines of finished rows, keyed; safe to append from threads."""

    def __init__(self, path: Path | None):
        self.path = path
        self.rows: dict[str, dict] = {}
        self._lock = threading.Lock()
        if path and path.exists():
            for line in path.read_text().splitlines():
                try:
                    item = json.loads(line)
                    self.rows[item["key"]] = item["row"]
                except (ValueError, KeyError):
                    continue

    @staticmethod
    def key(*parts: object) -> str:
        return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:24]

    def get(self, key: str) -> dict | None:
        return self.rows.get(key)

    def put(self, key: str, row: dict) -> None:
        with self._lock:
            self.rows[key] = row
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a") as f:
                    f.write(json.dumps({"key": key, "row": row}) + "\n")


def default_cache_path(bench_dir: Path) -> Path | None:
    if os.environ.get("PDFCTX_BENCH_NO_CACHE"):
        return None
    env = os.environ.get("PDFCTX_ANSWER_CACHE")
    return Path(env).expanduser() if env else bench_dir / "answer-cache.jsonl"
