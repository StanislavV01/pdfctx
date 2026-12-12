"""Regressions found by end-to-end and adversarial testing (v0.2 hardening)."""

from __future__ import annotations

import threading
import zipfile

import pytest

from pdfctx.library import Library
from pdfctx.parse import office, parse_document
from tests import docgen
from tests.pdfgen import TERMINATION_SENTENCE


def test_a_full_match_in_a_small_file_beats_partial_matches_on_a_pdf_page(tmp_path, report_pdf):
    """Rank positions alone let two weak matches on one PDF page beat a paragraph with every word."""
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "report.pdf").write_bytes(report_pdf.read_bytes())
    (folder / "policy.md").write_text(
        "# Travel\n\nEmployees must book flights fourteen days ahead of travel.\n"
    )
    lib = Library(tmp_path / "i.db", roots=[folder])
    top = lib.search("book flights fourteen days ahead", k=1)["results"][0]
    assert "fourteen days" in top["text"]


def test_refresh_does_not_wait_for_another_threads_reindex(tmp_path, report_pdf):
    lib = Library(tmp_path / "i.db", roots=[report_pdf], refresh_interval=0)
    held, release = threading.Event(), threading.Event()

    def busy():
        with lib._lock:  # what an indexing thread holds
            held.set()
            release.wait(5)

    t = threading.Thread(target=busy)
    t.start()
    held.wait(5)
    try:
        assert lib.refresh() is None  # returns at once instead of blocking
        assert lib.search("termination notice period", k=1)["results"]  # the current index still answers
    finally:
        release.set()
        t.join()


def test_hostile_office_files_fail_cleanly(tmp_path, monkeypatch):
    w = docgen.W
    monkeypatch.setattr(office, "MAX_XML_BYTES", 1000)
    with zipfile.ZipFile(tmp_path / "bomb.docx", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "word/document.xml", f"<w:document xmlns:w='{w}'><w:body>" + " " * 5000 + "</w:body></w:document>"
        )
    assert parse_document(tmp_path / "bomb.docx").error == "word/document.xml is too large"
    monkeypatch.undo()

    ents = "".join(f'<!ENTITY l{i} "{f"&l{i - 1};" * 10}">' for i in range(1, 10))
    laughs = f'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY l0 "lol">{ents}]><w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>&l9;</w:t></w:r></w:p></w:body></w:document>'  # noqa: E501
    with zipfile.ZipFile(tmp_path / "laughs.docx", "w") as z:
        z.writestr("word/document.xml", laughs)
    assert parse_document(tmp_path / "laughs.docx").status == "failed"

    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-VALUE")
    xxe = f'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file://{secret}">]><w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>&e; and enough normal text here</w:t></w:r></w:p></w:body></w:document>'  # noqa: E501
    with zipfile.ZipFile(tmp_path / "xxe.docx", "w") as z:
        z.writestr("word/document.xml", xxe)
    doc = parse_document(tmp_path / "xxe.docx")
    assert "TOP-SECRET-VALUE" not in " ".join(b.text for b in doc.blocks)


@pytest.mark.parametrize("name", ["report.docx", "deck.pptx"])
def test_truncated_office_files_fail_cleanly(tmp_path, name):
    full = tmp_path / f"full-{name}"
    (docgen.make_docx if name.endswith("docx") else docgen.make_pptx)(full)
    cut = tmp_path / name
    cut.write_bytes(full.read_bytes()[: full.stat().st_size // 2])
    assert parse_document(cut).status == "failed"


def test_deeply_nested_and_unclosed_html(tmp_path):
    deep = tmp_path / "deep.html"
    deep.write_text("<div>" * 20000 + "deeply nested text for the parser" + "</div>" * 20000)
    assert "deeply nested text" in " ".join(b.text for b in parse_document(deep).blocks)
    loose = tmp_path / "loose.html"
    loose.write_text(
        "<h2>Title<p>first para<table><tr><td>a<td>b<tr><td>c<td>d</table><p>" + TERMINATION_SENTENCE
    )
    doc = parse_document(loose)
    assert any(b.kind == "table" for b in doc.blocks)
    assert TERMINATION_SENTENCE in " ".join(b.text for b in doc.blocks)


def test_symlink_loops_and_odd_names_are_safe(tmp_path):
    folder = tmp_path / "docs"
    (folder / "loop").mkdir(parents=True)
    (folder / "loop" / "up").symlink_to(folder, target_is_directory=True)
    (folder / "ząb #1 (final).md").write_text("# Ząb\n\nA paragraph long enough to be indexed properly.")
    lib = Library(tmp_path / "i.db", roots=[folder])
    files = [d["file"] for d in lib.list_documents()["documents"]]
    assert len(files) == 1 and files[0].endswith("ząb #1 (final).md")
