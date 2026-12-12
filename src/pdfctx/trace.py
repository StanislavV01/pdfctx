"""Timing and decision logs for one search: which stage took how long and what routing decided.

Pass a Trace to search() to fill it, or set PDFCTX_LOG=debug (or configure the "pdfctx" logger) to get
one log line per search with the stage timings. Tracing costs a few perf_counter calls per stage.
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

log = logging.getLogger("pdfctx")

_level = os.environ.get("PDFCTX_LOG", "").upper()
if _level and not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(getattr(logging, _level, logging.INFO))


@dataclass
class Trace:
    """Stage timings in milliseconds, in order, plus free-form facts a stage records."""

    stages: dict[str, float] = field(default_factory=dict)
    facts: dict[str, object] = field(default_factory=dict)

    @contextmanager
    def stage(self, name: str):
        t = time.perf_counter()
        try:
            yield
        finally:
            self.stages[name] = self.stages.get(name, 0.0) + (time.perf_counter() - t) * 1000

    def note(self, **facts: object) -> None:
        self.facts.update(facts)

    @property
    def total_ms(self) -> float:
        return sum(self.stages.values())

    def line(self) -> str:
        parts = " ".join(f"{k}={v:.1f}" for k, v in self.stages.items())
        facts = " ".join(f"{k}={v}" for k, v in self.facts.items() if not isinstance(v, list | dict))
        return f"search total={self.total_ms:.1f}ms {parts} {facts}".strip()


def emit(trace: Trace) -> None:
    if log.isEnabledFor(logging.DEBUG):
        log.debug(trace.line())
