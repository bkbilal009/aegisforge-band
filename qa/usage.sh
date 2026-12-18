#!/usr/bin/env bash
# After the final judged run only: write usage.json into the result repository.
# Exclude every session that touched the workspace but was not a seat, e.g. this QA
# assistant's own session: ./usage.sh bd5f6217-cfb0-46ba-8bcd-9b408ca79165
set -euo pipefail
source "$(dirname "$0")/env.sh"
excludes=(); for id in "$@"; do excludes+=(--exclude "$id"); done
cd "$KIT"
"$PY" -m harness usage "$WORKSPACE" --out "$RESULT/usage.json" "${excludes[@]}"
echo "review the session list above, then commit $RESULT/usage.json"
