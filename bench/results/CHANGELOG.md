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
