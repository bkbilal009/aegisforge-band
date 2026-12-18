#!/usr/bin/env bash
# Before submitting (guide: "Before you submit", steps 1-2), on a FRESH CLONE of the pushed repo.
#   ./preflight.sh https://github.com/bkbilal009/aegisforge-band.git
set -euo pipefail
source "$(dirname "$0")/env.sh"
url=${1:?pushed repository URL}
clone=$(mktemp -d)/submission
git clone -q "$url" "$clone"
echo "== nested repositories (must be none)"
find "$clone" -mindepth 2 -name .git -print
git -C "$clone" ls-files -s | awk '$1=="160000"{print "submodule/gitlink: "$4}'
echo "== harness check (gates 1, 2, mandates half of 4, layout, credentials)"
cd "$KIT"
"$PY" -m harness check "$clone" --track exposure
echo "== isolated --all (gate 3 and which folders claim their stage)"
RESULT="$clone" "$QA/check.sh" exposure all isolated
