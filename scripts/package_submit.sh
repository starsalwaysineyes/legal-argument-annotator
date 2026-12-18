#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d)"
OUT="${1:-${ROOT}/submit_legal-argument-annotator_${STAMP}.zip}"

cd "$ROOT"
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "Error: not inside a git repository." >&2
    exit 1
fi

git archive --format=zip --prefix=legal-argument-annotator/ --output="$OUT" HEAD
echo "Created clean submission archive:"
ls -lh "$OUT"
