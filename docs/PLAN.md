# pdfctx: where it stands and what comes next

Updated 2026-12-13, after v0.4. Numbers are FinanceBench evidence-page recall@10 unless noted; "held-out"
is the `test` split (67 questions, a third of the filings), never used to pick a setting.

## Where it stands

| | v0.2.0 | v0.3 |
|---|---|---|
| held-out, all 84 filings | 0.373 | 0.627 |
| held-out, one filing | 0.567 | 0.672 |
| corpus latency p50 / p95 | 148 / 274 ms | 53 / 186 ms |
| LegalBench-RAG recall@1 / @32 (not tuned on) | 0.423 / 0.688 | 0.479 / 0.690 |
| agent answers, told the filing (strict / lenient) | – | 0.776 / 0.970, the same as PageIndex |
| agent answers, all filings (strict / lenient) | – | 0.791 / 0.955 (page search 0.746 / 0.955) |

Index-time work is unchanged (no model, no key, no re-index needed for v0.3: statement tags are computed
from stored blocks on first search).

## What is left, by cause (held-out, v0.3)

`python -m bench.diagnose --split test` puts each miss in one bucket:

| bucket | questions | what it means |
|---|---|---|
| hit | 42 | evidence page in the top 10 across all filings |
| in-document ranking | 22 | even inside the right filing the page is outside the top 10 (11 not in the top 100) |
| cross-document ranking | 2 | right filing routed, outranked by another |
| routing | 1 | right filing not among the routed ones |
| extraction | 0 | evidence numbers missing from the indexed page |

The in-document misses are mostly **qualitative questions** (14 of 22 are "domain-relevant"): legal
proceedings, acquisitions, primary customers, geographies, cyclicality, a CEO's background. The answer is
a paragraph that shares few words with the question ("legal battles" vs "Item 3. Legal Proceedings",
"Contingencies"). Lexical search plus statement tags cannot close that gap.

## Plan, in order

Each step is measured the same way: tune on `tune`, then confirm on data that was not used. Because
`test` has now been run once for v0.3, the next changes are confirmed on **LegalBench-RAG** and on a
second finance set (step 5) as well, and `test` is reported, not tuned on.

1. **Section intent** (in-document ranking, qualitative questions). Map common question intents to the
   sections that answer them in any filing or contract: legal → "Legal Proceedings", "Contingencies",
   "Litigation"; acquisitions → "Acquisitions", "Business Combinations"; customers → "Customers",
   "Concentration"; geography → "Geographic Information", "Segment"; risk/cyclicality → "Risk Factors";
   officers → "Executive Officers". Favour units whose section path matches, the way statement pages are
   favoured now. Expected: 5–10 of the 22. Cost: no model, a few ms.
2. **Optional small reranker for the top 30**, only for questions that hit no statement or section
   intent. The v0.2 cross-encoder gained +0.040 R@10 but took 8.5 s on CPU; a quantized small reranker
   (ONNX, int8) must stay under 300 ms or it stays off by default. Ships as `pdfctx[rerank]`.
3. **Done in v0.4: agent answers** (`bench/agent.py`): page BM25, pdfctx v0.3, full filing
   in context, and `pdfctx-read` (a strong model reads the routed filing section by section). Retrieval
   moved from 0.373 to 0.627 on these questions; the answer number should follow.
4. **Done in v0.4: head-to-head with PageIndex** (open-source version) on the same 67 questions with the same answering
   model. PageIndex reports 98.7% with its commercial agent (Mafin 2.5); nobody has published a like-for-
   like run. Publish whatever comes out.
5. **A second held-out set.** Candidates: a sample of another public filing QA set with page labels, or
   20–30 hand-labelled questions on filings outside FinanceBench. Without it, gains past v0.3 cannot be
   told apart from fitting FinanceBench.
6. **Tail latency.** Corpus p95 is 186 ms, from broad OR queries plus glossary expansion over 84 filings.
   Prune query terms by rarity before the corpus-wide pass, and skip that pass when auto routing filters
   to one document (already the case) or two.
7. **Logs for users.** Return the trace with `search(..., debug=true)` in the MCP and HTTP tools and add
   `pdfctx explain "<question>"`, which prints the routing decision, the statement or section intent and
   the stage timings, so a wrong answer can be diagnosed without reading code.

## Not planned

- Dense vectors by default: the 84-filing index did not finish embedding inside the 5-hour CI limit, and
  lexical + structure now leads on every number above.
- Re-tuning on `test`: it would make the held-out number meaningless.

## After v0.4

- **Anonymised names, page search:** done (0.910 lenient vs pdfctx 0.940).
- **Under a 3-call limit** (all 67) strict is tied at 0.746; page search answers two more under lenient
  grading. The one setting where pdfctx is not ahead.
- **Count PageIndex's chat tokens**: its answer calls bypass the ledger hooks (OpenAI Agents SDK).
- **All 150 questions:** done. pdfctx 0.753 / 0.960, page search 0.713 / 0.960 (strict 8 won, 2 lost).
- **Directory listing:** the Claude directory accepts local MCP servers only from Verified
  organizations; a hosted pdfctx (remote MCP connector) is the route for an unverified account.
