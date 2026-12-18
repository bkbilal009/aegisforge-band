#!/usr/bin/env bash
# Run the harness on one stage folder (or --all) and log the verdict to ledger.tsv.
#   ./check.sh exposure 2            # isolated mode (how judges grade), next free s2-NN dir
#   ./check.sh exposure 2 host       # host mode while iterating
#   ./check.sh toy all               # every folder of the toy repo
set -euo pipefail
source "$(dirname "$0")/env.sh"
track=${1:?track: exposure or toy}; stage=${2:?stage number or all}; mode=${3:-isolated}
repo=$([ "$track" = toy ] && echo "$TOY_RESULT" || echo "$RESULT")
prefix=$([ "$track" = toy ] && echo toy-)s${stage}
mkdir -p "$CHECKS"
n=1; while [ -e "$CHECKS/$prefix-$mode-$(printf %02d $n)" ]; do n=$((n+1)); done
out="$CHECKS/$prefix-$mode-$(printf %02d $n)"
what=$([ "$stage" = all ] && echo --all || echo "--stage $stage")
rev=$(git -C "$repo" rev-parse --short HEAD 2>/dev/null || echo none)
started=$(date +%s)
cd "$KIT"
set +e
"$PY" -m harness run --track "$track" --repo "$repo" $what --mode "$mode" --out "$out" 2>&1 \
  | tee "$out.console.txt"
status=${PIPESTATUS[0]}
set -e
mv "$out.console.txt" "$out/console.txt" 2>/dev/null || true
claimed=$(grep -m1 -o 'claimed stage: .*' "$out/console.txt" 2>/dev/null || echo "claimed stage: ?")
ledger="$QA/ledger.tsv"
[ -f "$ledger" ] || printf 'when\ttrack\tstage\tmode\trevision\tseconds\texit\tverdict\tout\n' > "$ledger"
printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "$track" "$stage" "$mode" \
  "$rev" "$(( $(date +%s) - started ))" "$status" "$claimed" "$out" >> "$ledger"
echo "logged to $ledger"
exit "$status"
