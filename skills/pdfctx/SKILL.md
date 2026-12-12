---
name: pdfctx
description: Use when a question needs facts from documents in the project (PDF, Word, PowerPoint, HTML, Markdown: reports, filings, contracts, decks, papers, manuals), especially long ones. Reads only the parts that matter through the pdfctx tools and cites the page, instead of loading whole files.
---

# Reading long documents with pdfctx

The pdfctx tools index every PDF, Word, PowerPoint, HTML and Markdown file in the project folder and let you read them the way an analyst
does: look at the structure, jump to the right place, read the exact table row, cite it.
Never load a whole document into context when these tools can answer.

## Workflow

1. **Find the document.** `list_documents` shows what is indexed and whether each file parsed
   (`ok`, `no_text`, `encrypted`, `failed`). Skip files that did not parse and say so.
   With many similar files (several companies or years), call `find_documents(question)` and
   keep the top documents' ids for the next calls.
2. **Search first for specific facts.** `search(query, doc_ids, k)` returns paragraphs, tables or
   single table rows with page, box and section path. Use the document's own words when you can
   guess them ("purchases of property, plant and equipment" rather than "capex").
3. **Use the outline for anything broader.** `outline(doc_id)` returns the section tree with ids
   and pages. Pick sections from it and read them with `read_section(section_id, max_tokens)`.
4. **Read tables whole when numbers matter.** A search hit on a row carries a table id;
   `get_table(table_id)` returns the full table with its caption and headers, so you can check the
   year and the units before you use a number.
5. **Pack context under a budget.** `context_pack(query, budget_tokens)` returns the best evidence,
   deduplicated and in document order, within the token budget you give.
6. **Read whole documents in chunks.** For questions that need everything ("list every…",
   "summarise", "how did X change across the report"), call `plan_read(doc_id, question)`, then
   read every chunk with `read_chunk`. If you can run sub-agents, give each a few chunks and ask
   for facts with block ids; then merge their notes yourself.
7. **Cite.** For every fact you report, call `cite(block_id)` and give the file and page. The user
   can open the page and see the box.

## Rules

- Report a number only after reading the table or sentence it comes from, with its units and period.
- If the evidence is not in the documents, say so; do not fill the gap from memory.
- For questions that need the whole document, use plan_read and read every chunk; do not answer
  from search hits alone.
