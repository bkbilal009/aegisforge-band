#!/usr/bin/env bash
# Prepare a fresh toy practice repository (guide: "Practice on the toy example").
# Pass a label to keep several rehearsals side by side: ./rehearse-toy.sh 3seat
set -euo pipefail
source "$(dirname "$0")/env.sh"
label=${1:-}
dest="$TOY_RESULT${label:+-$label}"
[ -e "$dest" ] && { echo "$dest exists; pick another label"; exit 1; }
mkdir -p "$dest/stage-1" "$dest/mandates"
cp "$KIT"/scaffold/* "$dest/stage-1/"
cp "$KIT"/challenges/toy/mandates/*.md "$dest/mandates/"
git -C "$dest" init -q -b main
echo "toy repository: $(cd "$dest" && pwd)"
echo "paste this path into the Band room with the toy stage-1 spec; then:"
echo "  TOY_RESULT=$dest ./check.sh toy 1 host"
