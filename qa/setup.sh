#!/usr/bin/env bash
# One-time: Python 3.12+ venv for the harness, its requirements and Chromium; then a sanity check.
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$KIT"
if [ ! -x .venv/bin/python ]; then
  if command -v uv >/dev/null; then uv venv --python 3.13 .venv
  else python3.12 -m venv .venv; fi
fi
if command -v uv >/dev/null; then uv pip install --python .venv/bin/python -r harness/requirements.txt
else .venv/bin/python -m pip install -r harness/requirements.txt; fi
.venv/bin/python -m playwright install chromium
.venv/bin/python -m harness --help >/dev/null && echo "harness OK"
command -v docker >/dev/null && docker info >/dev/null 2>&1 && echo "docker OK" \
  || echo "BLOCKER: no running Docker daemon - harness run cannot build stage folders"
