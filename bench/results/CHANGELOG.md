# Retrieval changes, measured

FinanceBench open set, 150 questions, doc scope unless noted. R@k = evidence-page recall@k,
tok = mean tokens of the top-5 passages. Every change was kept or reverted on these numbers.

## Starting point (v0, BM25 only, no page logic)

| system | R@1 | R@3 | R@5 | R@10 | MRR | tok |
|---|---|---|---|---|---|---|
| baseline (page BM25) | 0.147 | 0.233 | 0.360 | 0.507 | 0.230 | 4615 |
| structure | 0.180 | 0.280 | 0.313 | 0.440 | 0.247 | 769 |
| + context prefix | 0.147 | 0.273 | 0.327 | 0.400 | 0.224 | 903 |
| + table rows | 0.153 | 0.287 | 0.340 | 0.433 | 0.237 | 839 |

Small units win at rank 1 and cost 6× fewer tokens, but lose recall@5/10. The miss analysis showed two causes:
the top-5 wasted slots on several blocks from the same page, and a page with several matching blocks (strong
evidence) was not rewarded.

## Kept

1. **One result per page** (`per_page_cap=1`): tables R@10 0.433 → 0.500.
2. **Page evidence boost** (small-to-big). Each unit gets `page_boost ×` the score of the best *other* match on its
   page. A first version summed all other matches (R@5 0.420). It was replaced because a unit test showed that
   a page full of weak boilerplate matches could beat a strong answer elsewhere. The bounded version scores
   slightly lower and is robust.
3. **More candidates** (`k_candidates` 50 → 200) and **context weight 1.0** (was 0.5): R@1 0.153 → 0.180.
4. **Most specific match**: when a whole table and one of its rows both match, return the row (same page,
   fewer tokens).

Defaults were rounded (`page_boost=1.0`, not the best grid value 0.35), so they are not fitted to 150 questions.

| setting (tables index) | R@1 | R@3 | R@5 | R@10 | MRR | tok |
|---|---|---|---|---|---|---|
| cap1 | 0.153 | 0.293 | 0.347 | 0.500 | 0.249 | 898 |
| cap1 + sum-boost 0.5 | 0.133 | 0.287 | 0.420 | 0.533 | 0.245 | 631 |
| cap1 + sum-boost 0.35, k200, cw1 (best grid point) | 0.180 | 0.333 | 0.447 | 0.580 | 0.294 | 475 |
| cap1 + max-boost 0.0, k200, cw1 | 0.187 | 0.313 | 0.367 | 0.513 | 0.274 | 789 |
| **cap1 + max-boost 1.0, k200, cw1 (default)** | **0.160** | **0.307** | **0.400** | **0.553** | **0.263** | **461** |

## Reverted

- **Document routing for corpus scope** (score documents by their top-3 units and keep the top N): R@10 fell from
  0.193 to 0.120 / 0.153 / 0.153 for N = 1 / 2 / 3.
- **Sum-of-page boost**: see Kept 2.

## Kept: BM25-strength scoring (v0.2 hardening)

End-to-end testing on a mixed folder found that a Markdown file whose one paragraph matched every
word of the query ranked below 10-K pages with two partial matches each. Rank-based fusion (RRF) keeps
only positions, and the page boost then nearly doubles any page with two hits. With a single ranking
(no dense vectors), units are now scored by BM25 strength relative to the best match; RRF stays for
hybrid search. Chosen on `tune` with the page boost left at 1.0 (0.5 and 0.25 were tried and not
taken), then run once on `test`.

| R@10 | tune doc | tune corpus | test doc | test corpus | all doc | all corpus |
|---|---|---|---|---|---|---|
| rank fusion (before) | 0.759 | 0.626 | 0.567 | 0.298 | 0.673 | 0.480 |
| **BM25 strength (default)** | **0.759** | **0.602** | **0.567** | **0.373** | **0.673** | **0.500** |

All 150 questions, doc scope: R@1 0.200 → 0.207, R@5 0.500 → 0.520, MRR 0.332 → 0.334. Tune corpus
R@10 fell slightly (0.626 → 0.602) while held-out test rose (0.298 → 0.373); the change was taken for
the mixed-folder fix, not for these numbers.

## Kept: document cards and routing for corpus scope (v0.2)

Most corpus-scope misses were the wrong filing, not the wrong passage: 84 filings share the same
vocabulary. The earlier routing attempt (above, reverted) ranked documents by their best passages,
which carry that shared vocabulary. This one ranks them by a **card** per document: title, file name,
the cover pages (registrant name, form type, "fiscal year ended …") and top-level section titles, in
their own FTS table, plus the years the document is about (from the cover's period phrases, the title
and the file name). A query's target year is the latest year it names (`FY2015 to FY2016` → 2016).
Card rank gives 1/(1+rank), a target-year match adds 1.0, and scores are normalised to the best. In
corpus scope the top 3 documents get their own BM25 candidates, and their units are scored up to 2×.

Chosen on the `tune` split (55 filings' questions; the corpus is always all 84 filings), then run once
on `test`. Defaults are round numbers, not grid optima (`route_weight` 3 and 10 gave the same R@10 on tune).

| corpus scope, R@10 | tune (83 q) | test (67 q) | all (150 q) |
|---|---|---|---|
| no routing (v0.1 default) | 0.301 | 0.104 | 0.213 |
| **cards + routing, boost (default)** | **0.626** | **0.298** | **0.480** |
| cards + routing, search only the top 3 | 0.626 | 0.373 | — |
| cards without the year match | 0.422 | 0.164 | — |
| cards without file names (index option `card_file_name=False`) | — | — | 0.433 |

All 150 questions, default: R@1 0.073 → 0.140, R@3 0.113 → 0.260, R@5 0.180 → 0.347, MRR 0.110 → 0.229,
tokens@5 358 → 420, median latency 84 → 124 ms.

How far to trust it:
- FinanceBench file names state company, form and year. Without them the gain mostly holds (0.433),
  because the cover page says the same thing.
- The test split's questions are harder at every setting (doc scope R@10: 0.567 on test vs 0.673 on
  all), so the absolute test numbers are low; the relative gain (about 3×) is the stable part.
- "Filter" mode (search only the routed documents) did better on test (0.373) but not on tune; it was
  not chosen, because choosing it after seeing test would make test a tuning set.

## Corpus scope

The defaults were not tuned on corpus scope, but one corpus-scope change (document routing) was tried
and reverted, so this table is not fully untouched.

| system | R@1 | R@3 | R@5 | R@10 | MRR | tok |
|---|---|---|---|---|---|---|
| baseline | 0.093 | 0.107 | 0.120 | 0.187 | 0.112 | 4791 |
| pdfctx-tables | 0.073 | 0.127 | 0.147 | 0.200 | 0.108 | 399 |

The result is mixed: higher recall@3–10 at 12× fewer tokens, but lower rank-1. Most misses come from finding the
right filing among 84 similar 10-Ks. That is the next thing to work on, for example dense vectors.

## Re-run after the index-version fix

Earlier runs reused indexes built by an older parser, so parser fixes (year-as-section-number, table headers
as headings) were not measured. `INDEX_VERSION` now forces a rebuild. Fresh numbers, single-document scope:

| system | R@1 | R@3 | R@5 | R@10 | MRR | tok |
|---|---|---|---|---|---|---|
| baseline | 0.147 | 0.233 | 0.360 | 0.507 | 0.230 | 4615 |
| pdfctx-structure | 0.160 | 0.267 | 0.333 | 0.453 | 0.237 | 586 |
| pdfctx-context | 0.160 | 0.267 | 0.353 | 0.500 | 0.242 | 572 |
| pdfctx-tables | 0.167 | 0.313 | 0.393 | 0.567 | 0.270 | 461 |

The default improved slightly (R@10 0.553 → 0.567); the corpus table above is also from the fresh run.

## Kept: finance glossary (query expansion)

Lexical misses were mostly vocabulary: "capital expenditure" vs "Purchases of property, plant and
equipment". `glossary.py` adds line-item words for finance terms found in the question. Same index as
`pdfctx-tables`.

| system | R@1 | R@3 | R@5 | R@10 | MRR | tok |
|---|---|---|---|---|---|---|
| pdfctx-tables | 0.167 | 0.313 | 0.393 | 0.567 | 0.269 | 458 |
| pdfctx-glossary | 0.200 | 0.407 | 0.500 | 0.673 | 0.332 | 419 |

Paired bootstrap vs pdfctx-tables: R@10 +0.107 [+0.053, +0.167], 18 won / 2 lost; R@5 +0.107
[+0.053, +0.160]. By type (R@10): metrics-generated 0.64 → 0.78, domain-relevant 0.40 → 0.56,
novel-generated 0.66 → 0.68. Corpus scope R@10 0.200 → 0.213. Caveat: the entries are generic accounting
terms, but they were written knowing the benchmark's question style; no held-out split exists.

## Dense, rerank and pdf-mcp (CI, parallel workflow, commit c1cb3c5, no glossary)

| system | R@1 | R@3 | R@5 | R@10 | MRR | tok | p50 latency |
|---|---|---|---|---|---|---|---|
| pdfctx-rerank | 0.267 | 0.447 | 0.540 | 0.713 | 0.389 | 505 | 8.5 s |
| pdf-mcp | 0.247 | 0.427 | 0.553 | 0.693 | 0.368 | 940 | 20.3 s |
| pdfctx-hybrid | did not finish in 5 h (embedding all units on a CI runner) | | | | | | |

Paired bootstrap against pdfctx-glossary (the default). pdf-mcp: R@10 +0.020 [−0.073, +0.107], R@1
+0.047 [−0.027, +0.120]. pdfctx-rerank: R@10 +0.040 [−0.033, +0.113], R@1 +0.067 [−0.013, +0.147]. All
three are statistically tied. R@10 by type (glossary / pdf-mcp / rerank): metrics-generated
0.78 / 0.72 / 0.86, domain-relevant 0.56 / 0.52 / 0.46, novel-generated 0.68 / 0.84 / 0.82.
Next experiment: glossary + rerank together, and rerank over BM25 candidates only (no dense pass) to
keep it fast.

## v0.3: logs, miss analysis, name-aware routing, statement pages

Method: every change was chosen on the `tune` split (83 questions) and run on `test` (67, other
filings) once, after the defaults were frozen. `bench/diagnose.py` traces each search (stage timings,
routing decision) and puts every miss in one bucket: extraction, in-document ranking, routing, or
cross-document ranking.

**Diagnosis of v0.2.0 (tune, corpus scope, 50/83 hits).** No misses came from text extraction (the
evidence's numbers were on the indexed page every time). 20 were in-document ranking (the page at 11–81
even when searching only the right filing; 9 of them primary statements, 3 segment tables), 12 were
cross-document ranking (routed correctly, then outranked by other filings), 1 was routing. The right
filing was the top card for only 54% of questions: long earnings releases (Ulta, MGM, J&J, Amcor)
outvoted the named company on generic words. Time: corpus search 138 ms p50, of which the corpus-wide
BM25 pass took 87 ms.

| step (tune) | corpus R@10 | doc R@10 | corpus p50 |
|---|---|---|---|
| v0.2.0 | 0.590 | 0.759 | 122 ms |
| + name-aware card scoring (`name_bonus=2`): top card right 54% → 86% | 0.590 | 0.759 | 120 ms |
| + routing weight 10 | 0.639 | 0.759 | 127 ms |
| filter to the top document only (`route_docs=1`, filter) | 0.675 | 0.759 | 39 ms |
| `route_mode=auto` (filter when named and ahead, else boost), `route_sure=0.8` | 0.651 | 0.759 | 61 ms |
| + statement boost 0.25 / 0.5 / **1.0** / 2.0 | 0.675 / 0.711 / **0.711** / 0.747 | 0.807 / 0.843 / **0.843** / 0.855 | 50 ms |
| + year settles same-company runners-up in auto mode | 0.747 | 0.843 | 54 ms |
| + segment pages for segment/region questions | 0.783 | 0.892 | 51 ms |
| + `k_candidates` 200 → 500 | 0.783 | 0.904 | 49 ms |

Not kept:
- **Filter to the top document always.** Best on tune (0.675 before statements), but FinanceBench always
  names one filing; a unit test with five equally relevant files showed it hides four of them. `auto`
  filters only when the query names the top document.
- **Reserved slots for runner-up documents** (last 2–3 of 10): 0.626–0.663, below top-1 filtering.
- **Statement-page candidates by rowid** (BM25 over the statement pages' units, added to the pool):
  the same +1 question as 500 candidates, at 258 ms instead of 42 ms (FTS5 re-runs the match per chunk).
- **FTS prefilter by document rowid range**: correct results, 1.8 s p50; SQLite chose a worse plan.
- Statement boost 2.0 scored slightly higher on tune; 1.0 was kept as the middle of the plateau.

**Held-out (`test`, run once):** corpus R@10 0.373 → 0.627 (+0.254, 95% CI [+0.164, +0.358], 17 won,
0 lost), doc 0.567 → 0.672 (+0.104 [+0.030, +0.194], 8 won, 1 lost). All 150: corpus 0.500 → 0.713,
doc 0.673 → 0.800. Corpus latency p50 148 → 53 ms.

**What is left (test, 67):** 42 hits, 22 in-document ranking, 2 cross-document, 1 routing. The
in-document misses are mostly qualitative questions (14 of 22 "domain-relevant": legal proceedings,
acquisitions, customers, geographies, cyclicality) whose answer is a paragraph that shares few words
with the question; 11 of them are not in the top 100. See docs/PLAN.md.

**LegalBench-RAG (not tuned on, run in CI on the branch):** recall@1 0.423 → 0.479, @8 0.578 → 0.581,
@32 0.688 → 0.690, precision@32 0.010 → 0.032, latency p50 35 → 14 ms. Contracts name their parties, so
name-aware routing and auto filtering carry over.

## v0.4: section intent for open-ended questions

v0.3's remaining misses were mostly open-ended questions (legal proceedings, acquisitions, customers,
geographies, risk) whose answer shares few words with the question. `intents.py` maps a question's
intent to the headings that answer it in any filing (the standard 10-K items and note titles:
"Legal Proceedings", "Commitments and Contingencies", "Business Combinations", "Risk Factors",
"Executive Officers"…) and favours units under those headings (`section_boost`).

| section_boost (tune) | corpus R@10 | doc R@10 | corpus R@1 |
|---|---|---|---|
| 0 (v0.3) | 0.783 | 0.904 | 0.386 |
| 0.5 | 0.807 | 0.916 | 0.373 |
| **1.0** | **0.807** | **0.916** | 0.361 |
| 2.0 | 0.819 | 0.928 | 0.361 |

1.0 kept, matching statement_boost. **Test** (67): corpus R@10 0.627 → 0.702, doc 0.672 → 0.746;
all 150: corpus 0.713 → 0.760, doc 0.800 → 0.840. Corpus R@1 dips by one question (0.194 → 0.179).

Caveat: the categories of the held-out misses (legal, acquisitions, customers) were seen while
diagnosing v0.3, so this test number is not as clean as v0.3's. The map follows the 10-K item list,
not those questions, and LegalBench-RAG (never tuned on) is unchanged (recall@1 0.479, @32 0.690):
contract questions rarely carry these intents, so it confirms no harm rather than a gain.

## v0.4: agent benchmark, cost controls, page context, PageIndex head-to-head

**Agent benchmark** (`bench/agent.py`): a model answers with tools for up to 12 turns; one grader call
gives a strict and a lenient (Mafin 2.5 criteria) verdict. Same model (`gpt-6.2-sol`) and grader
(`gpt-6.2-astra`) for every system; held-out test split.

What the first runs showed, and what changed because of it:

1. With giveaway file names (`AMCOR_2020_10K`) a page-search agent skips the "which document?" step.
   Added `--anon` (opaque names, cards built without file names).
2. Under a 3-call limit pdfctx lost (0.866 vs 0.940 lenient): it returned single rows and paragraphs, so
   the agent computed ratios from partial balance sheets and listed two of three acquisitions. Search now
   returns the whole text of the top result pages, the page of the statement a line-item question asks
   about first (12k chars), 3 pages by default. One call, told the filing, now returns the evidence page
   in full for 62.7% of test questions (page search 25.4%) at 3.7k tokens.
3. A text edit had silently failed to pass `page_text` through the benchmark's search tool, so one paid
   screening run measured the old behaviour (0.833 lenient); a test now pins the forwarded fields.
4. The harness was expensive (about 55M tokens over two days with PageIndex indexing and failed runs).
   Now: old tool results cut to 800 chars after two turns, 40k tokens per question, a hard per-run
   budget, one grader call, a token ledger, an answer cache, a stratified 30-question screening sample,
   PageIndex indexing only with `--allow-index`, and one paid run at a time (concurrency group). The
   whole final campaign below used about 4.9M tokens (plus PageIndex's uncounted chat calls).

**Results (test, 67 questions unless noted):**

| setting | system | strict | lenient | calls | tokens/q |
|---|---|---|---|---|---|
| told the filing | pdfctx | 0.776 | 0.970 | 2.2 | 11.5k |
| told the filing | PageIndex 0.8.11 | 0.776 | 0.970 | n/a | not counted |
| all filings | pdfctx | 0.791 | 0.955 | 2.9 | 13.5k |
| all filings | page-level BM25 | 0.746 | 0.955 | 4.3 | 16.6k |
| all filings, anonymised names | pdfctx | 0.746 | 0.940 | 3.2 | 15.2k |
| 3-call limit, 30-question sample | pdfctx | 0.733 | 0.900 | 2.3 | 10.2k |
| 3-call limit, 30-question sample | page-level BM25 | 0.833 | 0.933 | 3.3 | 10.4k |

pdfctx vs PageIndex, question by question: lenient identical (both miss the same 2); strict 3 won, 3 lost.
pdfctx vs page search (all filings): strict 5 won, 2 lost; lenient 1 and 1. The anonymised page-search
run stopped on exhausted credits (the budget guard skipped every question instead of failing them), so
it is not reported.

### v0.4 follow-up runs (2026-12-13, after the release)

- **Anonymised names, page search** (test, 67): 0.716 strict / 0.910 lenient, 4.5 calls, 19.2k tokens
  per question, against pdfctx's 0.746 / 0.940 at 15.2k. Paired: strict 5 won 3 lost, lenient 3 won 1
  lost. 1.32M tokens.
- **All 150 questions, all filings**: pdfctx 0.753 / 0.960 (2.4 calls, 12.0k tokens). Page search
  answered 87 before the run's 3.2M-token cap: on those 87, pdfctx 0.759 / 0.977 vs 0.713 / 0.977
  (4 strict wins, 0 losses), 11.2k vs 14.8k tokens. The test answers were paid for again because the
  answer cache's code hash included `__version__` (bumped to 0.4.0); the hash now ignores version lines.
- Campaign total since the cost controls: about 9.4M tokens (plus PageIndex's uncounted chat calls).
- **All 150, page search completed** (63 remaining questions, the 87 answered ones reused from the
  cache via `--code-version`; 0.97M tokens): 0.713 / 0.960, 3.8 calls, 14.9k tokens. Against pdfctx's
  0.753 / 0.960: strict 8 won, 2 lost (+0.040, 95% CI [0.000, +0.080]), lenient 1 and 1, 19% fewer
  tokens.
- **3-call limit, all 67** (1.07M tokens): pdfctx 0.746 / 0.940 (2.2 calls, 9.9k tokens), page search
  0.746 / 0.970 (3.1 calls, 9.8k tokens). Strict tie; page search two questions ahead under lenient.

## v0.4.1: table headers across page breaks

A table that continues on the next page without its own header now inherits the header of the last table on
the previous page (same number of value columns, no heading in between, no new title of its own). Over the 84
FinanceBench filings this fires on 37 of 8,865 tables; spot checks (3M 2018 p. 57, Boeing 2018 p. 113, CVS 2018
p. 347) gave the right years. Retrieval, corpus scope, all 150, fresh index: R@3/R@5/R@10 unchanged
(0.553 / 0.653 / 0.760); R@1 0.280 → 0.273 (one question moved from rank 1 to 2). The change is for row
correctness ("Debt premiums | 2018: 302" instead of "col1: 302"), not ranking.
