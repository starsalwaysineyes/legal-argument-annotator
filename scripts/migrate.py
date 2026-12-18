"""幂等 SQL 迁移执行器（记录在 schema_migrations 表）。"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "migrations"


def run_migrations(database_url: str | None = None) -> list[str]:
    url = database_url or os.environ["DATABASE_URL"]
    applied: list[str] = []
    with psycopg.connect(url, autocommit=False) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        conn.commit()
        existing = {
            row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if sql_file.name in existing:
                continue
            sql = sql_file.read_text(encoding="utf-8")
            print(f"[migrate] applying {sql_file.name}...")
            conn.execute(sql)
            conn.execute(
                "INSERT INTO schema_migrations (version) VALUES (%s)", (sql_file.name,)
            )
            conn.commit()
            applied.append(sql_file.name)
    if not applied:
        print("[migrate] database schema is up to date.")
    return applied


if __name__ == "__main__":
    run_migrations()
