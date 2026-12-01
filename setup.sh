#!/usr/bin/env bash
# One-click setup for macOS/Linux:  ./setup.sh   (add --no-start to skip launching)
set -euo pipefail
cd "$(dirname "$0")"

PY=$(command -v python3 || command -v python || true)
[ -n "$PY" ] || { echo "Python 3.10+ not found. Install it and re-run."; exit 1; }

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -e ".[dev]"
[ -f .env ] || { cp .env.example .env; echo "Created .env - add your LLM API key there."; }

echo "Setup complete. Chrome must be installed (Selenium downloads the driver automatically)."
[ "${1:-}" = "--no-start" ] || .venv/bin/testpilot serve
