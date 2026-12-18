#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-web}"

if [ "$MODE" = "mailsandbox" ]; then
    echo "[entrypoint] starting local SMTP mail sandbox..."
    exec python3 /srv/app/scripts/mail_sandbox.py
fi

echo "[entrypoint] waiting for PostgreSQL..."
python3 - <<'PY'
import os, time, psycopg
url = os.environ["DATABASE_URL"]
for i in range(60):
    try:
        with psycopg.connect(url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
        print("[entrypoint] PostgreSQL is ready.")
        break
    except Exception as exc:
        if i == 59:
            raise
        print(f"[entrypoint] waiting ({i+1}/60): {exc}")
        time.sleep(1.5)
PY

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "[entrypoint] running SQL migrations..."
    python3 /srv/app/scripts/migrate.py
    echo "[entrypoint] initializing admin & config..."
    python3 /srv/app/scripts/init_admin.py
    if [ "${SEED_DEMO:-false}" = "true" ]; then
        echo "[entrypoint] SEED_DEMO=true -> seeding demo dataset..."
        python3 /srv/app/scripts/seed_demo.py
    fi
fi

if [ "$MODE" = "worker" ]; then
    echo "[entrypoint] starting background worker..."
    exec python3 -m app.worker.main
else
    WORKERS="${GUNICORN_WORKERS:-2}"
    THREADS="${GUNICORN_THREADS:-4}"
    echo "[entrypoint] starting gunicorn (${WORKERS} workers x ${THREADS} threads)..."
    exec gunicorn \
        --bind 0.0.0.0:8000 \
        --worker-class gthread \
        --workers "$WORKERS" \
        --threads "$THREADS" \
        --timeout 120 \
        --access-logfile - \
        --error-logfile - \
        "app:create_app()"
fi
