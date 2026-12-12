"""Entry point of the Claude Desktop bundle: serve the folder the user picked over stdio."""

import sys

from pdfctx.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["serve", *sys.argv[1:]]))
