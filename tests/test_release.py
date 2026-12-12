from __future__ import annotations

import json
from pathlib import Path

from pdfctx.mcp_server import TOOLS
from scripts.check_versions import main as check_versions

ROOT = Path(__file__).resolve().parent.parent


def test_release_files_agree_on_the_version():
    assert check_versions([]) == 0


def test_desktop_bundle_lists_every_tool():
    manifest = json.loads((ROOT / "packaging/mcpb/manifest.json").read_text())
    assert [t["name"] for t in manifest["tools"]] == TOOLS


def test_registry_description_fits():
    server = json.loads((ROOT / "server.json").read_text())
    assert len(server["description"]) <= 100  # the official registry's limit
    assert server["name"] == "io.github.StanislavV01/pdfctx"


def test_readme_lists_every_tool():
    readme = (ROOT / "README.md").read_text()
    for name in TOOLS:
        assert f"`{name}" in readme, name
