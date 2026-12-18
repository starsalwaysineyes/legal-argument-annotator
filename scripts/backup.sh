#!/usr/bin/env bash
set -euo pipefail

DATA_DIR="${DATA_DIR:-/data}"
BACKUP_DIR="${DATA_DIR}/backups"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="${BACKUP_DIR}/backup_${STAMP}.tar.gz"
TMP="$(mktemp -d)"

mkdir -p "$BACKUP_DIR"
trap 'rm -rf "$TMP"' EXIT

PG_DUMP="/usr/lib/postgresql/16/bin/pg_dump"
[ -x "$PG_DUMP" ] || PG_DUMP="pg_dump"
"$PG_DUMP" --format=custom --file="${TMP}/database.dump" "${DATABASE_URL}"
mkdir -p "${TMP}/files"
for sub in cases guides; do
    if [ -d "${DATA_DIR}/${sub}" ]; then
        cp -a "${DATA_DIR}/${sub}" "${TMP}/files/"
    fi
done

tar -czf "$OUT" -C "$TMP" database.dump files
find "$BACKUP_DIR" -name 'backup_*.tar.gz' -type f -mtime +"$RETENTION_DAYS" -delete
echo "$OUT"
