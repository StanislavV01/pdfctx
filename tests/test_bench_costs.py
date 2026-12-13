"""Cost controls of the paid benchmarks: no network, no model."""

import pytest

from bench import agent, costs


def test_old_tool_results_are_cut_and_the_last_two_kept():
    history = [{"role": "user", "content": "q"}]
    history += [{"type": "function_call_output", "call_id": str(i), "output": "x" * 5000} for i in range(4)]
    agent._trim(history)
    assert [len(i.get("output", "")) for i in history[1:]][-2:] == [5000, 5000]
    assert all(len(i["output"]) < 900 for i in history[1:3])


def test_budget_stops_the_run():
    ledger = costs.Ledger(budget_tokens=100)
    ledger.add("agent", 80, 30)
    with pytest.raises(costs.BudgetSpent):
        ledger.check()
    assert ledger.summary()["by_part"]["agent"]["calls"] == 1


def test_answer_cache_survives_a_restart(tmp_path):
    path = tmp_path / "c.jsonl"
    c = costs.AnswerCache(path)
    key = c.key("agent-pdfctx", "model", 1, "q1")
    c.put(key, {"strict": True})
    assert costs.AnswerCache(path).get(key) == {"strict": True}


def test_one_grading_call_returns_both_verdicts(monkeypatch):
    calls = []

    def fake(body, ledger=None, part="agent"):
        calls.append(part)
        text = '{"strict": false, "lenient": true, "why": "rounding"}'
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}

    monkeypatch.setattr(agent, "_openai", fake)
    v = agent.grade_both("g", "q", "8.738", "work\nAnswer: 8.7")
    assert v == {"strict": False, "lenient": True, "why": "rounding"} and calls == ["grader"]


def test_question_cap_forces_an_answer(monkeypatch):
    bodies = []

    def fake(body, ledger=None, part="agent"):
        bodies.append(body)
        if "tools" in body:
            call = {"type": "function_call", "call_id": "c", "name": "t", "arguments": "{}"}
            return {"output": [call], "usage": {"input_tokens": 30_000, "output_tokens": 100}}
        msg = {"type": "message", "content": [{"type": "output_text", "text": "Answer: 1"}]}
        return {"output": [msg], "usage": {"input_tokens": 10, "output_tokens": 5}}

    class Tools:
        specs = (agent._fn("t", "t", {}, []),)

        def call(self, name, args):
            return "data"

    monkeypatch.setattr(agent, "_openai", fake)
    out = agent.run_agent("m", Tools(), "q", max_turns=12, cap=40_000)
    assert out["answer"] == "Answer: 1" and len(bodies) == 3  # 2 tool turns, then forced to answer


def test_agent_search_tool_passes_page_text_and_tables(tmp_path):
    """The benchmark's search tool must forward what Library.search returns for agents."""
    from pdfctx.library import Library

    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "r.md").write_text(
        "# Report\n\n## Consolidated Balance Sheets\n\n| Item | 2020 |\n|---|---|\n"
        "| Total current assets | 5 |\n| Total current liabilities | 4 |\n| Total assets | 9 |\n"
    )
    tools = agent.PdfctxTools.__new__(agent.PdfctxTools)
    tools.lib, tools.anon = Library(tmp_path / "i.db", roots=[folder]), False
    out = tools.call("search", {"query": "total current assets and liabilities"})
    assert any("page_text" in r for r in out)
    assert set(out[0]) <= set(agent.SEARCH_FIELDS)


def test_code_hash_ignores_a_version_bump(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text('__version__ = "0.3.0"\n')
    (pkg / "search.py").write_text("x = 1\n")
    before = costs.code_hash(pkg)
    (pkg / "__init__.py").write_text('__version__ = "0.4.0"\n')
    assert costs.code_hash(pkg) == before
    (pkg / "search.py").write_text("x = 2\n")
    assert costs.code_hash(pkg) != before
