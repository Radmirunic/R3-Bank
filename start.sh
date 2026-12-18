#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  if command -v python3 >/dev/null; then python3 -m venv .venv; else python -m venv .venv; fi
fi
if ! cmp -s requirements.txt .venv/r3-requirements.txt; then
  .venv/bin/python -m pip install -r requirements.txt
  cp requirements.txt .venv/r3-requirements.txt
fi
export PYTHONUTF8=1
exec .venv/bin/python app.py
