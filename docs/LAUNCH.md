# Launch kit

Everything needed to ship v0.2.0, in order. Items marked **(you)** need an account or a decision only
the owner can make; everything else is already in the repository.

## 1. Merge

The work arrives as stacked pull requests; merge them in order into `main`:

1. Release prep (PyPI, MCP registry, plugin, desktop bundle)
2. Formats (Word, PowerPoint, HTML, Markdown, text, optional Docling)
3. Multi-document search (cards, routing, `find_documents`)
4. Whole-document reading (`plan_read`, `read_chunk`, `ask_document`)
5. End-to-end benchmarks (answers, LegalBench-RAG)
6. Launch (prices, this kit)

## 2. Measure before announcing

Numbers in the announcement must come from runs anyone can repeat.

- [x] **(you)** Add the repository secret `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`.
- [x] Run **Actions → Answer and legal benchmarks** with `run=both`, `split=test`. (2026-12-12: page-bm25,
      pdfctx and LegalBench done; `full-doc` and `pdfctx-read` stopped when the OpenAI account ran out of
      credits. Add credits, then rerun with `run=answers`, `systems=full-doc,pdfctx-read`.)
- [x] Copy the answer table and the LegalBench-RAG recall@k into the README results section, with the
      date and the models used. Report losses as plainly as wins.
- [x] If `pdfctx` does not beat `page-bm25` on answer accuracy at the same budget, do not launch on
      accuracy: lead with cost and latency at equal accuracy, or fix first. (Result: 0.313 vs 0.269 on
      67 questions, not significant, so the launch leads with retrieval and token cost, not accuracy.)

## 3. Release

- [x] **(you)** pypi.org → Your projects → Publishing → add a trusted publisher: project `pdfctx`,
      owner `StanislavV01`, repository `pdfctx`, workflow `release.yml`, environment `pypi`.
- [x] **(you)** GitHub → Settings → Environments → create `pypi`.
- [x] `git tag v0.2.0 && git push origin v0.2.0`. The release workflow tests, publishes to PyPI,
      publishes `server.json` to the official MCP registry and attaches `pdfctx-v0.2.0.mcpb`.
- [ ] Check: `uvx pdfctx --version` prints 0.2.0; the server shows on
      `https://registry.modelcontextprotocol.io/v0/servers?search=pdfctx`; the `.mcpb` installs on a
      clean Mac and a clean Windows machine. (2026-12-12: PyPI install prints 0.2.0 and the registry
      lists 0.2.0; the `.mcpb` on clean machines is still to try.)
- [ ] **(you, paid Claude plan)** Submit the plugin at `claude.ai/directory/manage` → Submit new →
      Plugin bundle → this repository. A local MCP server is listed through a plugin; the directory no
      longer takes `.mcpb` files on their own.

## 4. pdfctx Cloud

- [ ] **(you)** A domain, a Fly.io account, Stripe prices for Pro ($19/month) and Team ($99/month),
      and an email sender. `docs/DEPLOY.md` lists every environment variable.
- [ ] **(you)** Review and publish `docs/PRIVACY.md` (a draft) at `/privacy`.
- [ ] Deploy, then run `deploy/smoke.sh` against the public URL.
- [ ] **(you)** Submit `https://<domain>/mcp` at `claude.ai/directory/manage` → MCP connector.

## 5. Announce (same day)

- [ ] Blog post below, on your site or dev.to, linking the results page.
- [ ] Show HN (text below), Tuesday to Thursday, 15:00–17:00 Warsaw time (morning US East).
- [ ] r/LocalLLaMA and r/ClaudeAI: the "no model to index, runs local" angle.
- [ ] Pull requests to `punkpeye/awesome-mcp-servers` and `appcypher/awesome-mcp-servers`.
- [ ] LangChain and LlamaIndex: a short tool wrapper is a follow-up; the MCP adapters work today.

---

## Blog post (draft)

**Agents should read documents the way analysts do**

Give an agent a 300-page annual report and it usually does one of two things. It stuffs the whole file
into its context, which is expensive and loses facts in the middle, or it searches chunks cut every
500 tokens, which splits tables from their headers and answers "capex" with the wrong year.

An analyst does neither. They open the table of contents, jump to the cash-flow statement, read the
row for the right year, and write down the page. pdfctx gives agents those moves as tools: `outline`,
`search` (paragraphs, tables and single table rows with their headers), `get_table`, `cite` (page and
box), and, for questions that need everything, `plan_read` and `read_chunk`, which split a document
along its sections so an agent or its sub-agents can read all of it.

What we measured, on public benchmarks with the runners in the repository:

- FinanceBench, one filing: the evidence page is in the top 10 for 67% of questions, against 51% for
  page search, with 11× fewer tokens.
- FinanceBench, all 84 filings at once: 50% against 21% before document routing. Each document gets a
  card (cover page, title, the years it covers), so "3M's FY2018 capex" lands in 3M's 2018 10-K.
- Answers: with the same model and a 4,000-token budget, 31% of held-out FinanceBench questions are
  answered correctly across all 84 filings, against 27% with page search. Small sample, so read it as
  "no worse, slightly better".
- LegalBench-RAG (contracts, NDAs, privacy policies): the answer text is in the first result for 42% of
  questions and in the top 32 for 69%, at 35 ms per search, with no model.

It indexes with no model and no API key, keeps everything in one SQLite file on your machine, and
reads PDF, Word, PowerPoint, HTML and Markdown. `uvx pdfctx serve ~/Documents` and point Claude,
Cursor or any MCP client at it.

Where it is weaker: scanned and chart-heavy PDFs (use the optional Docling backend), and questions
whose answer is spread over many documents.

## Show HN (draft)

**Show HN: pdfctx – let agents navigate long documents instead of stuffing or chunking them**

pdfctx is an open-source MCP server and Python library that turns PDFs, Word, PowerPoint, HTML and
Markdown into a section tree with tables read row by row, and gives agents tools to outline, search,
read sections and cite the page and bounding box. Indexing needs no LLM; everything stays local.

On FinanceBench it finds the evidence page in the top 10 for 67% of questions against 51% for page
search, using 11× fewer tokens; across all 84 filings, routing by document cards takes that from 21%
to 50%. Benchmarks, misses and what didn't work are in the repo.

I'd like feedback on: which documents break it, and whether `plan_read` (agent-driven map-and-merge
over a whole document) is the right shape for "summarise / list every…" questions.
