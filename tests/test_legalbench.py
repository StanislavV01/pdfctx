from __future__ import annotations

import json

import pytest

from bench import legalbench
from bench.legalbench import Case, paragraph_spans, precision_recall, weighted


def test_paragraph_spans_match_the_text_parser(tmp_path):
    from pdfctx.parse import parse_document

    text = "  First paragraph\nstill first.\n\n\n Second one.  \n\nThird\n"
    f = tmp_path / "a.txt"
    f.write_text(text)
    spans = paragraph_spans(text)
    assert [text[a:b] for a, b in spans] == ["First paragraph\nstill first.", "Second one.", "Third"]
    blocks = parse_document(f).blocks
    assert [b.text for b in blocks] == ["First paragraph\nstill first.", "Second one.", "Third"]


def test_precision_recall_by_characters():
    truth = [("a.txt", 10, 20)]
    assert precision_recall([("a.txt", 10, 20)], truth) == (1.0, 1.0)
    assert precision_recall([("a.txt", 0, 40)], truth) == (0.25, 1.0)
    assert precision_recall([("a.txt", 15, 20), ("b.txt", 15, 20)], truth) == (0.5, 0.5)
    assert precision_recall([], truth) == (0.0, 0.0)


def test_subsets_weigh_a_quarter_each():
    tests = [Case("cuad", "q", [])] * 3 + [Case("maud", "q", [])] + [Case("contractnli", "q", [])]
    tests += [Case("privacy_qa", "q", [])]
    assert weighted([1, 1, 1, 0, 0, 0], tests) == pytest.approx(0.25)


def test_run_end_to_end_on_a_tiny_corpus(tmp_path, monkeypatch):
    root = tmp_path / "legalbenchrag"
    tests_by_subset = {}
    for n, subset in enumerate(legalbench.SUBSETS):
        doc = (
            "This Agreement is made between the parties.\n\n"
            f"Clause {n}. The receiving party shall return all confidential information "
            f"within {n + 5} days.\n\n"
            "Governing law is the State of Delaware.\n"
        )
        (root / "corpus" / subset).mkdir(parents=True)
        (root / "corpus" / subset / "doc.txt").write_text(doc)
        start = doc.index(f"Clause {n}.")
        end = doc.index("\n\nGoverning")
        tests_by_subset[subset] = {
            "tests": [
                {
                    "query": f"Within how many days must confidential information be returned, clause {n}?",
                    "snippets": [{"file_path": f"{subset}/doc.txt", "span": [start, end]}],
                }
            ]
        }
    (root / "benchmarks").mkdir()
    for subset, data in tests_by_subset.items():
        (root / "benchmarks" / f"{subset}.json").write_text(json.dumps(data))
    monkeypatch.setattr(legalbench, "RESULTS", tmp_path / "results")
    report = legalbench.run(ks=(1, 2), bench_dir=tmp_path)
    assert report["questions"] == 4 and report["documents"] == 4
    assert report["metrics"]["recall@1"] == 1.0  # every clause found as the first snippet
    assert report["metrics"]["precision@1"] == 1.0
    assert (tmp_path / "results" / "legalbenchrag-mini-pdfctx.json").exists()


def test_missing_data_explains_where_to_get_it(tmp_path):
    with pytest.raises(SystemExit, match="Download it"):
        legalbench.load(tmp_path)
