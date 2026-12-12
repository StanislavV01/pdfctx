"""The real server over stdio, driven by the official MCP client, as Claude Desktop and Claude Code do."""

from __future__ import annotations

import asyncio
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from pdfctx.mcp_server import TOOLS
from tests import docgen
from tests.pdfgen import TERMINATION_SENTENCE


def test_stdio_server_end_to_end(tmp_path, report_pdf):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "report.pdf").write_bytes(report_pdf.read_bytes())
    docgen.make_docx(folder / "contract.docx")
    docgen.make_pptx(folder / "deck.pptx")

    async def run() -> None:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-c", "import sys; from pdfctx.cli import main; sys.exit(main())", "serve", str(folder)],
        )
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            init = await s.initialize()
            assert init.server_info.name == "pdfctx" and "plan_read" in init.instructions
            tools = {t.name: t for t in (await s.list_tools()).tools}
            assert set(TOOLS) <= set(tools)
            assert all(t.annotations.read_only_hint for t in tools.values())

            docs = (await s.call_tool("list_documents", {})).structured_content["documents"]
            assert sorted(d["status"] for d in docs) == ["ok", "ok", "ok"]
            hits = (
                await s.call_tool("search", {"query": "termination notice period", "k": 5})
            ).structured_content
            assert TERMINATION_SENTENCE in hits["results"][0]["text"]
            cited = (
                await s.call_tool("cite", {"block_id": hits["results"][0]["block_id"]})
            ).structured_content
            assert cited["page"] >= 1

            bad = await s.call_tool("outline", {"doc_id": "nope"})
            assert bad.is_error
            again = await s.call_tool("list_documents", {})
            assert not again.is_error  # the server survives tool errors

    asyncio.run(asyncio.wait_for(run(), timeout=120))
