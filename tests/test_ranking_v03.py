"""v0.3 ranking: name-aware routing, auto routing mode, statement pages and search traces."""

from __future__ import annotations

import logging
from types import SimpleNamespace

from pdfctx.cards import NameIndex, name_terms
from pdfctx.library import Library
from pdfctx.search import SearchConfig, route, search
from pdfctx.statements import page_kinds, query_kinds
from pdfctx.trace import Trace


def test_name_terms_keep_names_and_drop_periods_and_finance_words():
    assert name_terms("What is Lockheed Martin's 2 year revenue CAGR from FY2020 to FY2022?") == [
        "lockheed",
        "martin",
    ]
    assert name_terms("Are JnJ's FY2022 financials that of a high growth company?") == ["jnj"]
    assert name_terms("Does 3M maintain a stable dividend?") == ["3m"]
    assert name_terms("As of Q2'2023, is Pfizer spinning off a segment?") == ["pfizer"]
    assert name_terms("what is the termination notice period") == []


def test_name_index_weights_rare_words_and_matches_prefixes_and_joined_names():
    idx = NameIndex.build(
        [
            ("lmt", "LOCKHEEDMARTIN 2022 10K Annual Report Company"),
            ("jpm", "JPMorgan Chase & Co. Quarterly Report Company"),
            ("ulta", "Ulta Beauty Annual Report Company operating margin"),
        ]
    )
    assert idx.score("lmt", ["lockheed", "martin"]) == 1.0  # joined on the card
    assert idx.score("ulta", ["lockheed", "martin"]) == 0.0
    assert 0 < idx.score("jpm", ["jpm"]) < 1  # prefix of JPMorgan: partial credit
    assert idx.score("jpm", ["company"]) == 1.0 and idx.score("lmt", ["company"]) == 1.0
    assert idx.score("ulta", ["nosuchword"]) == 0.0  # on no card: says nothing


def _filing(folder, name, company, year, body):
    (folder / name).write_text(
        f"# Annual Report\n\nFor the fiscal year ended December 31, {year}. {company}, Delaware.\n\n{body}\n"
    )


def test_named_company_beats_a_long_generic_document(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    generic = " ".join(["operating margin revenue growth adjusted earnings"] * 40)
    _filing(folder, "release.md", "Ulta Beauty Inc", 2022, generic)
    _filing(folder, "lmt.md", "Lockheed Martin Corporation", 2022, "Net sales were 65,984.")
    for i in range(3):
        _filing(folder, f"other{i}.md", f"Company{i} Inc", 2022, "Sales were flat.")
    lib = Library(tmp_path / "i.db", roots=[folder])
    lib.refresh(force=True)
    q = "What drove operating margin and revenue growth at Lockheed Martin in FY2022?"
    top = route(lib.store, q, 3)
    assert lib.store.get_document(top[0].doc_id).path.endswith("lmt.md")
    assert top[0].named == 1.0
    plain = route(lib.store, q, 3, name_bonus=0.0)  # without names the generic document wins
    assert lib.store.get_document(plain[0].doc_id).path.endswith("release.md")


def test_auto_mode_filters_to_a_named_document_but_spreads_a_generic_query(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    for company in ("Acme", "Globex", "Initech", "Umbrella"):
        _filing(
            folder,
            f"{company.lower()}.md",
            f"{company} Corporation",
            2022,
            "The termination notice period is 30 days.",
        )
    lib = Library(tmp_path / "i.db", roots=[folder])
    lib.refresh(force=True)
    cfg = SearchConfig(route_mode="auto")
    tr = Trace()
    hits = search(lib.store, "Globex termination notice period", k=8, config=cfg, trace=tr)
    assert tr.facts["route_mode"] == "filter"
    assert {lib.store.get_document(h.doc_id).path.rsplit("/", 1)[-1] for h in hits} == {"globex.md"}
    tr = Trace()
    hits = search(lib.store, "termination notice period", k=8, config=cfg, trace=tr)
    assert tr.facts["route_mode"] == "boost"
    assert len({h.doc_id for h in hits}) == 4


def test_auto_mode_lets_the_year_pick_among_one_companys_filings(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    for year in (2020, 2021, 2022):
        _filing(folder, f"globex-{year}.md", "Globex Corporation", year, f"Net sales were {year}0.")
    _filing(folder, "other.md", "Initech Corporation", 2022, "Net sales were flat.")
    lib = Library(tmp_path / "i.db", roots=[folder])
    lib.refresh(force=True)
    tr = Trace()
    hits = search(lib.store, "Globex net sales FY2021", k=5, config=SearchConfig(route_mode="auto"), trace=tr)
    assert tr.facts["route_mode"] == "filter"
    assert {lib.store.get_document(h.doc_id).path.rsplit("/", 1)[-1] for h in hits} == {"globex-2021.md"}


def _block(page, kind, text, rows=None, caption=""):
    return SimpleNamespace(page=page, kind=kind, text=text, rows=rows, caption=caption)


def test_page_kinds_from_titles_and_row_labels_but_not_references():
    blocks = [
        _block(
            1, "paragraph", "See the Consolidated Balance Sheets for details of receivables."
        ),  # a reference
        _block(5, "heading", "CONSOLIDATED STATEMENTS OF CASH FLOWS"),
        _block(7, "table", "", rows=[["Total assets", "10"], ["Total liabilities", "4"]]),  # no title
        _block(9, "table", "", rows=[["Net sales", "5"], ["Cost of sales", "3"], ["Net income", "1"]]),
        _block(11, "heading", "Segment results – managed basis"),
    ]
    kinds = page_kinds(blocks[1:])
    assert kinds == {5: {"cash"}, 7: {"balance"}, 9: {"income"}, 11: {"segment"}}
    # a page that only mentions a statement mid-text is not one, once the mention is past the top
    long = _block(2, "paragraph", "x " * 300 + "refer to the consolidated balance sheets")
    assert page_kinds([long]) == {}


def test_query_kinds():
    assert query_kinds("What is Amcor's year end FY2020 net AR?") == {"balance"}
    assert query_kinds("FY2019 - FY2020 total revenue growth rate for Block") == {"income"}
    assert query_kinds("Does Adobe have an improving free cash flow conversion?") == {"cash"}
    assert query_kinds("DPO: 365 * average accounts payable / COGS") == {"balance", "income"}
    assert query_kinds("Which of JPM's business segments had the lowest net revenue?") == {"segment"}
    assert query_kinds("Is Pfizer spinning off a large business?") == set()


def test_statement_pages_are_favoured_for_line_item_questions(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "r.md").write_text(
        "# Annual report\n\n## Management discussion\n\n"
        "Accounts receivable, net increased as accounts receivable collections slowed; accounts receivable "
        "remain a focus.\n\n"
        "## Consolidated Balance Sheets\n\n"
        "| Item | 2020 |\n|---|---|\n| Accounts receivable, net | 1,616 |\n| Total assets | 9,000 |\n"
        "| Total liabilities | 5,000 |\n"
    )
    lib = Library(tmp_path / "i.db", roots=[folder])
    lib.refresh(force=True)
    q = "What is the year end accounts receivable, net?"
    on = search(lib.store, q, k=1, config=SearchConfig(statement_boost=1.0))[0]
    assert "1,616" in lib.cite(on.block_id)["text"]


def test_trace_records_stages_and_logs_one_line(tmp_path, caplog):
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "a.md").write_text("# A\n\nThe termination notice period is 30 days.\n")
    lib = Library(tmp_path / "i.db", roots=[folder])
    lib.refresh(force=True)
    tr = Trace()
    with caplog.at_level(logging.DEBUG, logger="pdfctx"):
        search(lib.store, "termination notice", k=3, trace=tr)
    assert "bm25" in tr.stages and tr.total_ms > 0 and tr.facts["hits"] >= 1
    assert any(r.getMessage().startswith("search total=") for r in caplog.records)


def test_route_caches_belong_to_their_store(tmp_path):
    """Two indexes with the same number of cards must not share cached names (id() is reused)."""
    for n, company in enumerate(("Globex", "Initech")):
        folder = tmp_path / f"f{n}"
        folder.mkdir()
        _filing(folder, "a.md", f"{company} Corporation", 2021, "Net sales were 10.")
        _filing(folder, "b.md", "Umbrella Corporation", 2021, "Net sales were 20.")
        _filing(folder, "c.md", "Hooli Corporation", 2021, "Net sales were 30.")
        _filing(folder, "d.md", "Vandelay Corporation", 2021, "Net sales were 40.")
        lib = Library(tmp_path / f"i{n}.db", roots=[folder])
        lib.refresh(force=True)
        top = route(lib.store, f"{company} net sales", 3)
        assert lib.store.get_document(top[0].doc_id).path.endswith("a.md")
        assert top[0].named == 1.0
        lib.store.close()
        del lib


def test_question_intents_and_section_paths():
    from pdfctx.intents import question_intents, section_path, section_pattern

    assert question_intents("Has Boeing reported any ongoing legal battles?") == ["legal"]
    assert question_intents("What are major acquisitions that Amcor has done?") == ["acquisitions"]
    assert question_intents("Is Pfizer spinning off a business?") == ["divestiture"]
    assert question_intents("What is Amcor's year end net AR?") == []
    rx = section_pattern(["legal"])
    assert rx.search(
        section_path("3M 10-K › Item 1. Financial Statements › NOTE 14. Commitments and Contingencies")
    )
    assert not rx.search(
        section_path("Legal Services Inc annual report › Item 7. MD&A")
    )  # title is not a section


def test_open_ended_question_lands_in_the_section_that_answers_it(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "k.md").write_text(
        "# Annual report\n\n## Item 1A. Risk Factors\n\n"
        "The company is involved in price competition.\n\n"
        "## Item 3. Legal Proceedings\n\n"
        "The company is involved in several class actions alleging defects in products sold in several "
        "states between 2019 and 2022, and in related claims by distributors.\n"
    )
    lib = Library(tmp_path / "i.db", roots=[folder])
    lib.refresh(force=True)
    q = "Is the company involved in any lawsuits?"  # no word of the answer, only its intent
    on = search(lib.store, q, k=1, config=SearchConfig(section_boost=1.0))[0]
    off = search(lib.store, q, k=1, config=SearchConfig(section_boost=0.0))[0]
    assert "class actions" in lib.cite(on.block_id)["text"]
    assert "class actions" not in lib.cite(off.block_id)["text"]


def test_row_hits_carry_their_small_table(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "r.md").write_text(
        "# Report\n\n## Consolidated Balance Sheets\n\n| Item | 2021 | 2020 |\n|---|---|---|\n"
        "| Accounts receivable, net | 1,864 | 1,616 |\n| Inventories | 2,000 | 1,800 |\n"
        "| Total assets | 9 | 8 |\n"
    )
    lib = Library(tmp_path / "i.db", roots=[folder])
    hits = lib.search("accounts receivable 2020", k=3, expand_pages=0)["results"]
    row = next(h for h in hits if h["match"] == "row")
    assert "Inventories" in row["table"] and "1,616" in row["text"]
    assert sum("table" in h for h in hits) == 1  # once per table


def test_top_result_pages_come_with_their_whole_text(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "r.md").write_text(
        "# Report\n\n## Acquisitions\n\nIn fiscal 2023 the company acquired a Czech plant.\n\n"
        "It also bought a Shanghai factory.\n\nA third deal added a New Zealand machine maker.\n"
    )
    lib = Library(tmp_path / "i.db", roots=[folder])
    hits = lib.search("Czech acquisition fiscal 2023", k=3)["results"]
    assert "New Zealand" in hits[0]["page_text"]  # the rest of the list, from the same page
    assert sum("page_text" in h for h in hits) == 1  # one page here, expanded once
    assert all("page_text" not in h for h in lib.search("Czech", k=3, expand_pages=0)["results"])


def test_statement_page_gets_full_text_before_better_ranked_pages(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    notes = "\n\n".join(
        f"## Note {i}\n\nCurrent liabilities and current assets of the joint venture {i} were reviewed."
        for i in range(4)
    )
    (folder / "r.md").write_text(
        "# Report\n\n" + notes + "\n\n## Consolidated Balance Sheets\n\n| Item | 2020 |\n|---|---|\n"
        "| Cash | 1 |\n| Total current assets | 5 |\n| Total current liabilities | 4 |\n"
        "| Total assets | 9 |\n| Total liabilities | 7 |\n"
    )
    lib = Library(tmp_path / "i.db", roots=[folder])
    hits = lib.search("total current assets and current liabilities", k=6, expand_pages=1)["results"]
    expanded = [h for h in hits if "page_text" in h]
    assert len(expanded) == 1 and "Total current assets" in expanded[0]["page_text"]
