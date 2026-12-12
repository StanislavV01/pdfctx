from __future__ import annotations

import json
import re

import pytest

from bench import answers
from bench.answers import final_answer, grade
from bench.financebench import BENCH_DIR, Question

HAS_DATA = (BENCH_DIR / "data" / "financebench_open_source.jsonl").exists()


def test_final_answer_takes_the_last_answer_line():
    assert final_answer("Capex was 1,577.\nAnswer: $1,577 million") == "$1,577 million"
    assert final_answer("Answer: 3\nthinking again\nAnswer: 4") == "4"
    assert final_answer("just text") == ""  # no marker: callers grade the whole answer


def test_grade_reads_json_and_survives_noise():
    q = Question("1", "D", "q?", "1577", set(), [])
    assert grade(lambda s, u, m: 'Sure: {"correct": true, "why": "match"}', q, "1,577") == (True, "match")
    assert grade(lambda s, u, m: "no json here", q, "x")[0] is False
    assert grade(lambda s, u, m: '{"correct": tru', q, "x")[0] is False


@pytest.mark.skipif(not HAS_DATA, reason="no FinanceBench data")
def test_run_wires_every_system_to_the_same_models(tmp_path, monkeypatch):
    monkeypatch.setattr(answers, "RESULTS", tmp_path)
    seen: dict[str, list[str]] = {}

    def answer_llm(system, user, max_tokens):
        seen.setdefault(system[:30], []).append(user)
        if "one part" in system:  # pdfctx-read map step
            m = re.search(r"\[b(\d+)\][^\[]*1,577", user)
            return f"capex 1,577 [b{m.group(1)}]" if m else "NONE"
        found = "1,577" in user
        return "Answer: $1,577 million" if found else "Answer: not in context"

    def grader_llm(system, user, max_tokens):
        cand = user.split("Candidate answer:")[1]
        return json.dumps({"correct": "1,577" in cand, "why": "test"})

    reports = answers.run(
        ["page-bm25", "pdfctx", "full-doc", "pdfctx-read"],
        limit=1,  # 3M FY2018 capex: 1,577
        answer_llm=answer_llm,
        grader_llm=grader_llm,
    )
    by = {r["system"]: r for r in reports}
    assert by["pdfctx"]["metrics"]["accuracy"] == 1.0
    assert by["full-doc"]["metrics"]["accuracy"] == 1.0  # the whole filing has the number
    assert by["pdfctx-read"]["metrics"]["accuracy"] == 1.0
    assert by["pdfctx"]["metrics"]["context_tokens_mean"] <= 4000
    assert by["full-doc"]["metrics"]["context_tokens_mean"] <= 150_000
    assert by["full-doc"]["metrics"]["context_tokens_mean"] > by["pdfctx"]["metrics"]["context_tokens_mean"]
    assert (tmp_path / "answers-doc-pdfctx.json").exists()
