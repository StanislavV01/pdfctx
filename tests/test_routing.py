from __future__ import annotations

from pathlib import Path

import pytest

from pdfctx.cards import build_card, name_words, query_years
from pdfctx.library import Library
from pdfctx.mcp_server import TOOLS
from pdfctx.parse.model import ParsedDoc, RawBlock
from pdfctx.search import SearchConfig, route, search
from tests.docgen import make_markdown

BOX = (0.0, 0.0, 0.0, 0.0)


def _doc(path: str, cover: str, body: str) -> ParsedDoc:
    blocks = [RawBlock("paragraph", 1, BOX, cover), RawBlock("paragraph", 3, BOX, body)]
    return ParsedDoc(Path(path), Path(path).stem, 3, blocks=blocks)


def test_name_words_split_codes():
    assert name_words(Path("AMCOR_2023Q4_EARNINGS.pdf")) == "AMCOR 2023 Q 4 EARNINGS"
    assert name_words(Path("bestBuy-10K.pdf")) == "best Buy 10 K"


def test_query_years_reads_fiscal_and_quarter_forms():
    assert query_years("What is the FY2018 capex for 3M?") == [2018]
    assert query_years("change from FY2015 to FY2016") == [2015, 2016]
    assert query_years("Q2 2023 liquidity") == [2023]
    assert query_years("Q2'23 liquidity") == [2023]
    assert query_years("Q2’23 liquidity") == [2023]
    assert query_years("Q2'99 liquidity") == [1999]
    assert query_years("revenue in 1999 vs 2001") == [1999, 2001]
    assert query_years("12,345 units at 300 dpi") == []
    assert query_years("12018 units") == []


def test_card_years_come_from_cover_period_name_and_title():
    doc = _doc(
        "BESTBUY_2024Q2_10Q.pdf",
        "FORM 10-Q For the quarterly period ended July 29, 2023 BEST BUY CO., INC.",
        "Revenue was up in 2019 compared with 2018.",  # body years are not what the document is about
    )
    card = build_card(doc, [])
    assert card.years == [2023, 2024]
    assert "BEST BUY" in card.text and "BESTBUY 2024 Q 2 10 Q" in card.text
    assert "2019" not in card.text
    assert build_card(doc, [], use_file_name=False).years == [2023]


@pytest.fixture
def filings(tmp_path):
    """Six near-identical filings: two companies × three years, same wording, different numbers."""
    folder = tmp_path / "filings"
    folder.mkdir()
    for company in ("Acme", "Globex"):
        for year in (2021, 2022, 2023):
            capex = {"Acme": 100, "Globex": 900}[company] + year - 2020
            (folder / f"{company.lower()}-annual-{year}.md").write_text(
                f"# {company} Corporation Annual Report\n\n"
                f"For the fiscal year ended December 31, {year}. {company} Corporation, Delaware.\n\n"
                "## Cash flows\n\n"
                "Purchases of property, plant and equipment were stable across the business.\n\n"
                "| Cash flows | Amount |\n|---|---|\n"
                f"| Purchases of property, plant and equipment | {capex} |\n"
            )
    make_markdown(folder / "notes.md")  # an unrelated document
    return folder


def test_route_picks_company_and_year(filings, tmp_path):
    lib = Library(tmp_path / "i.db", roots=[filings])
    lib.refresh(force=True)
    top = route(lib.store, "What were Globex's purchases of property, plant and equipment in FY2022?", 3)
    first = lib.store.get_document(top[0].doc_id)
    assert first.path.endswith("globex-annual-2022.md")
    assert top[0].year_match and top[0].score == 1.0


def test_route_reads_short_quarter_year(filings, tmp_path):
    lib = Library(tmp_path / "i.db", roots=[filings])
    lib.refresh(force=True)
    top = route(lib.store, "Globex Q2'23 purchases of property, plant and equipment", 3)
    first = lib.store.get_document(top[0].doc_id)
    assert first.path.endswith("globex-annual-2023.md")
    assert top[0].year_match and top[0].score == 1.0


def test_corpus_search_lands_in_the_routed_document(filings, tmp_path):
    lib = Library(tmp_path / "i.db", roots=[filings])
    q = "Globex purchases of property, plant and equipment FY2022"
    hit = lib.search(q, k=1)["results"][0]
    assert lib.cite(hit["block_id"])["file"].endswith("globex-annual-2022.md")
    # without routing, six documents tie on the same words and the right one is luck
    plain = search(lib.store, q, k=6, config=SearchConfig(route_docs=0))
    assert len({h.doc_id for h in plain}) > 1


def test_filter_mode_searches_only_routed_documents(filings, tmp_path):
    lib = Library(tmp_path / "i.db", roots=[filings])
    lib.refresh(force=True)
    cfg = SearchConfig(route_docs=1, route_mode="filter")
    hits = search(lib.store, "Acme capex purchases of property FY2021", k=5, config=cfg)
    assert {lib.store.get_document(h.doc_id).path.rsplit("/", 1)[-1] for h in hits} == {"acme-annual-2021.md"}


def test_explicit_doc_ids_are_never_rerouted(filings, tmp_path):
    lib = Library(tmp_path / "i.db", roots=[filings])
    docs = {d["file"].rsplit("/", 1)[-1]: d["id"] for d in lib.list_documents()["documents"]}
    hits = lib.search("Globex FY2022 purchases", doc_ids=[docs["acme-annual-2021.md"]], k=3)["results"]
    assert {h["doc_id"] for h in hits} == {docs["acme-annual-2021.md"]}


def test_find_documents_tool(filings, tmp_path):
    assert "find_documents" in TOOLS
    lib = Library(tmp_path / "i.db", roots=[filings])
    out = lib.find_documents("Acme annual report 2023", k=3)["documents"]
    assert out[0]["file"].endswith("acme-annual-2023.md")
    assert out[0]["years"] == [2023] and out[0]["year_match"] is True
    assert "fiscal year ended December 31, 2023" in out[0]["cover"]
    assert [d["score"] for d in out] == sorted((d["score"] for d in out), reverse=True)
    with pytest.raises(Exception, match="non-empty"):
        lib.find_documents("  ")
