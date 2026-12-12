from __future__ import annotations

import re

import pytest

from pdfctx.errors import PdfctxError
from pdfctx.library import Library
from pdfctx.mcp_server import OPTIONAL_TOOLS, TOOLS
from pdfctx.reading import parse_chunk_id
from tests.pdfgen import TERMINATION_SENTENCE

FILLER = (
    "The committee reviewed operations, staffing, suppliers and the outlook for each region in detail. "
    "Management discussed the risks it monitors and the controls that address them during the year. "
)


def make_long(path):
    """About 12 × 700 tokens in 12 top-level sections; the answer is in section 9 only."""
    parts = ["# Annual Review\n"]
    for n in range(1, 13):
        parts.append(f"## {n} Topic number {n}\n")
        for k in range(10):
            parts.append(FILLER * 3)
            if n == 9 and k == 4:
                parts.append(TERMINATION_SENTENCE)
            parts.append("")
    path.write_text("\n\n".join(parts))
    return path


@pytest.fixture
def lib(tmp_path):
    return Library(tmp_path / "i.db", roots=[make_long(tmp_path / "review.md")])


def _doc_id(lib):
    return lib.list_documents()["documents"][0]["id"]


def test_plan_covers_every_block_once_in_order_within_the_size(lib):
    doc = _doc_id(lib)
    plan = lib.plan_read(doc, chunk_tokens=1000)
    blocks = lib.store.blocks_for(doc)
    covered = []
    for c in plan["chunks"]:
        _, first, last = parse_chunk_id(c["chunk_id"])
        covered.extend(range(first, last + 1))
        if last > first:  # a chunk of one oversized block may exceed the size; others may not
            assert c["tokens"] <= 1000
    assert covered == [b.idx for b in blocks]
    assert plan["total_tokens"] == sum(max(b.tokens, 1) for b in blocks)
    assert "read_chunk" in plan["how_to"]


def test_chunks_hold_whole_sections_when_sections_fit(lib):
    doc = _doc_id(lib)
    plan = lib.plan_read(doc, chunk_tokens=3000)  # each section is about 1,450 tokens
    blocks = {b.idx: b for b in lib.store.blocks_for(doc)}
    starts = [blocks[parse_chunk_id(c["chunk_id"])[1]] for c in plan["chunks"][1:]]
    assert starts and all(b.kind == "heading" for b in starts)
    assert all(len(c["sections"]) == 2 for c in plan["chunks"][1:])


def test_relevance_points_at_the_chunk_with_the_answer(lib):
    doc = _doc_id(lib)
    plan = lib.plan_read(doc, question="termination notice period", chunk_tokens=1000)
    best = max(plan["chunks"], key=lambda c: c["relevance"])
    assert best["relevance"] == 1.0
    text = " ".join(b["text"] for b in lib.read_chunk(best["chunk_id"])["blocks"])
    assert TERMINATION_SENTENCE in text


def test_read_chunk_returns_blocks_with_paths_and_rejects_bad_ids(lib):
    doc = _doc_id(lib)
    first = lib.plan_read(doc, chunk_tokens=1000)["chunks"][0]
    out = lib.read_chunk(first["chunk_id"])
    assert out["blocks"][0]["section_path"] is not None
    assert all("block_id" in b and "page" in b for b in out["blocks"])
    for bad in ("nope", f"{doc}:c5-2", f"{doc}:c90000-90001"):
        with pytest.raises(PdfctxError):
            lib.read_chunk(bad)
    with pytest.raises(PdfctxError):
        lib.plan_read(doc, chunk_tokens=10)


def test_ask_document_maps_every_chunk_and_cites_real_blocks(tmp_path):
    calls = []

    def fake_llm(system, user, max_tokens):
        calls.append(system)
        if "one part" in system:
            m = re.search(r"\[b(\d+)\] \(p\. \d+\) [^\[]*" + re.escape(TERMINATION_SENTENCE), user)
            return f"Notice period is ninety days [b{m.group(1)}]" if m else "NONE"
        assert "Notes from pages" in user
        ref = re.search(r"\[b\d+\]", user).group(0)
        return f"Ninety days {ref} and a made-up one [b99999]."

    lib = Library(tmp_path / "i.db", roots=[make_long(tmp_path / "review.md")], llm=fake_llm)
    doc = _doc_id(lib)
    n_chunks = len(lib.plan_read(doc, chunk_tokens=1000)["chunks"])
    out = lib.ask_document(doc, "What is the termination notice period?", chunk_tokens=1000)
    assert out["chunks_read"] == n_chunks and out["chunks_with_notes"] == 1
    assert len(calls) == n_chunks + 1  # one map call per chunk, one merge
    assert len(out["citations"]) == 1  # the invented block id is dropped
    assert TERMINATION_SENTENCE in lib.cite(out["citations"][0]["block_id"])["text"]


def test_ask_document_without_a_model_explains_the_alternative(lib):
    with pytest.raises(PdfctxError, match="plan_read"):
        lib.ask_document(_doc_id(lib), "anything")


def test_tool_lists():
    assert {"plan_read", "read_chunk"} <= set(TOOLS)
    assert OPTIONAL_TOOLS == ["ask_document"] and "ask_document" not in TOOLS


def test_openai_and_anthropic_requests(monkeypatch):
    from pdfctx import reading

    sent = []

    def fake_post(url, headers, body):
        sent.append((url, headers, body))
        if "openai" in url:
            return {"choices": [{"message": {"content": "from openai"}}]}
        return {"content": [{"type": "text", "text": "from anthropic"}]}

    monkeypatch.setattr(reading, "_post", fake_post)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert reading.provider() is None and reading.llm_from_env() is None

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert reading.provider() == "openai"
    assert reading.llm_from_env()("sys", "user", 100) == "from openai"
    url, headers, body = sent[-1]
    assert url.endswith("/v1/chat/completions") and headers["authorization"] == "Bearer sk-test"
    assert body["model"] == "gpt-6.2-sol" and body["messages"][0] == {"role": "system", "content": "sys"}

    monkeypatch.setenv("ANTHROPIC_API_KEY", "ak-test")  # Anthropic wins when both are set
    assert reading.llm_from_env("claude-x")("sys", "user", 100) == "from anthropic"
    url, headers, body = sent[-1]
    assert url.endswith("/v1/messages") and body["model"] == "claude-x" and body["system"] == "sys"
