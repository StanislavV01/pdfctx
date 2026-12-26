from __future__ import annotations

import pytest

from pdfctx import embed
from pdfctx.errors import PdfctxError
from pdfctx.indexer import index_paths
from pdfctx.search import route, search
from pdfctx.store import Store


def test_search_and_route_non_positive_limits_return_empty(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("# Alpha\n\nRevenue grew in 2025.\n", encoding="utf-8")
    (docs / "b.md").write_text("# Beta\n\nRevenue fell in 2025.\n", encoding="utf-8")

    store = Store(tmp_path / "index.db")
    try:
        index_paths(store, [docs])
        assert len(search(store, "revenue", k=2)) >= 1
        assert search(store, "revenue", k=0) == []
        assert search(store, "revenue", k=-1) == []
        assert len(route(store, "revenue", n=2)) == 2
        assert route(store, "revenue", n=0) == []
        assert route(store, "revenue", n=-1) == []
    finally:
        store.close()


@pytest.mark.parametrize("cls", [embed.OpenAIEmbedder, embed.VoyageEmbedder])
def test_remote_embedder_reorders_and_validates_indices(monkeypatch, cls):
    monkeypatch.setattr(
        embed,
        "_post",
        lambda *_args: {
            "data": [
                {"index": 1, "embedding": [0.0, 3.0]},
                {"index": 0, "embedding": [4.0, 0.0]},
            ]
        },
    )
    vecs = cls().embed(["first", "second"])
    assert vecs == [[1.0, 0.0], [0.0, 1.0]]

    for bad in (
        {"data": [{"index": 0, "embedding": [1.0, 0.0]}]},
        {"data": [{"index": 0, "embedding": [1.0, 0.0]}, {"index": 0, "embedding": [0.0, 1.0]}]},
        {"data": [{"index": 0, "embedding": [1.0, 0.0]}, {"index": 2, "embedding": [0.0, 1.0]}]},
        {"data": [{"index": 0, "embedding": [float("nan"), 0.0]}, {"index": 1, "embedding": [0.0, 1.0]}]},
    ):
        monkeypatch.setattr(embed, "_post", lambda *_args, payload=bad: payload)
        with pytest.raises(PdfctxError):
            cls().embed(["first", "second"])


@pytest.mark.parametrize(("cls", "key"), [(embed.CohereReranker, "results"), (embed.VoyageReranker, "data")])
def test_remote_reranker_reorders_and_validates_responses(monkeypatch, cls, key):
    monkeypatch.setattr(
        embed,
        "_post",
        lambda *_args: {key: [{"index": 1, "relevance_score": 0.25}, {"index": 0, "relevance_score": 0.9}]},
    )
    assert cls().score("query", ["a", "b"]) == [0.9, 0.25]
    assert cls().score("query", []) == []

    for bad in (
        {key: [{"index": 0, "relevance_score": 0.9}]},
        {key: [{"index": 0, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]},
        {key: [{"index": 0, "relevance_score": 0.9}, {"index": 1, "relevance_score": float("nan")}]},
    ):
        monkeypatch.setattr(embed, "_post", lambda *_args, payload=bad: payload)
        with pytest.raises(PdfctxError):
            cls().score("query", ["a", "b"])
