"""Fail when the release files disagree on the version (or with the tag, when one is given).

python scripts/check_versions.py [VERSION]
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _json(path: str) -> dict:
    return json.loads((ROOT / path).read_text())


def _toml(path: str) -> dict:
    return tomllib.loads((ROOT / path).read_text())


def versions() -> dict[str, str]:
    init = (ROOT / "src/pdfctx/__init__.py").read_text()
    server = _json("server.json")
    return {
        "pyproject.toml": _toml("pyproject.toml")["project"]["version"],
        "src/pdfctx/__init__.py": re.search(r'__version__ = "([^"]+)"', init).group(1),
        "server.json": server["version"],
        "server.json packages[0]": server["packages"][0]["version"],
        ".claude-plugin/plugin.json": _json(".claude-plugin/plugin.json")["version"],
        "packaging/mcpb/manifest.json": _json("packaging/mcpb/manifest.json")["version"],
        "packaging/mcpb/pyproject.toml": _toml("packaging/mcpb/pyproject.toml")["project"]["version"],
    }


def main(argv: list[str]) -> int:
    found = versions()
    expected = argv[0] if argv else found["pyproject.toml"]
    wrong = {f: v for f, v in found.items() if v != expected}
    for f, v in wrong.items():
        print(f"{f}: {v} (expected {expected})", file=sys.stderr)
    readme = (ROOT / "README.md").read_text()
    if "mcp-name: io.github.StanislavV01/pdfctx" not in readme:
        print("README.md: missing the mcp-name line the MCP registry checks", file=sys.stderr)
        return 1
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
