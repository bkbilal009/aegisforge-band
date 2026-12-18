# Shared paths for the QA scripts. Source it, or override any variable before running.
# WORKSPACE is the folder the seats are told about; this QA folder stays OUTSIDE it.
: "${WORKSPACE:=$HOME/Desktop/hackathon}"
: "${KIT:=$WORKSPACE/starfield-buildathon-2026}"
: "${RESULT:=$WORKSPACE/band-work/result}"
: "${TOY_RESULT:=$WORKSPACE/band-work/toy-result}"
: "${CHECKS:=$WORKSPACE/band-work/checks}"
: "${PY:=$KIT/.venv/bin/python}"
QA="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
export WORKSPACE KIT RESULT TOY_RESULT CHECKS PY QA
