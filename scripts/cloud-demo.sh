#!/usr/bin/env bash
# pdfctx Cloud on your machine: landing, pricing, email sign-in, workspace app, metrics, API keys.
#   ./scripts/cloud-demo.sh
# The sign-in link is printed in this terminal (no email is sent locally). New workspaces start on the
# Team plan here so a full 10-K fits. Stop with Ctrl+C. Needs Python 3.11+ and Node 20+.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3}
if ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  echo "pdfctx needs Python 3.11+ ($PY is $("$PY" -V 2>&1)). Try: PYTHON=python3.12 $0"
  exit 1
fi
command -v npm >/dev/null || { echo "npm not found: install Node 20+ (brew install node)"; exit 1; }

[ -d .venv ] || "$PY" -m venv .venv
# shellcheck disable=SC1091
. .venv/bin/activate
echo "==> installing pdfctx"
pip install -q --upgrade pip
pip install -q -e ".[dev]"

if [ ! -f demo-docs/3M_2018_10K.pdf ]; then
  echo "==> downloading 3M's 2018 10-K to upload in the app"
  mkdir -p demo-docs
  curl -sSfL -o demo-docs/3M_2018_10K.pdf \
    https://raw.githubusercontent.com/patronus-ai/financebench/cc39aeb4afdf33909ee1412188bf89035950c2eb/pdfs/3M_2018_10K.pdf
fi

echo "==> installing the web app"
(cd web && { [ -d node_modules ] || npm install --no-audit --no-fund; })

echo "==> starting pdfctx cloud API on 127.0.0.1:8000 (data in ./cloud-data)"
PDFCTX_DEFAULT_PLAN=team PDFCTX_WEB_ORIGIN=http://localhost:3000 \
  pdfctx serve-cloud --data ./cloud-data --public-url http://localhost:3000 &
API_PID=$!
trap 'kill $API_PID 2>/dev/null || true' EXIT INT TERM
for _ in $(seq 1 60); do curl -sf http://127.0.0.1:8000/healthz >/dev/null && break; sleep 1; done

cat <<MSG

==> open http://localhost:3000
    1. Start free → enter any email → the sign-in link appears below in this terminal ("sign-in link for …").
       Open it in the same browser and press Continue.
    2. Documents → Upload PDF → demo-docs/3M_2018_10K.pdf (indexing takes ~20 s).
    3. Metrics → Build table (years: 2016-2018) → click a value to see its source row.
    4. API keys → Create key → connect Claude Code with the command shown there.

MSG
cd web && NEXT_PUBLIC_PDFCTX_MODE=cloud npm run dev
