"""环境变量驱动的应用配置（QA.Portable2）。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _as_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    app_env: str
    app_base_path: str
    secret_key: str
    database_url: str
    data_dir: Path
    session_cookie_secure: bool
    session_ttl_minutes: int
    max_upload_bytes: int
    show_demo_hint: bool
    smtp_enabled: bool
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_use_tls: bool
    smtp_from: str
    worker_poll_seconds: float
    backup_retention_days: int

    @classmethod
    def from_env(cls) -> Settings:
        max_mb = int(os.environ.get("MAX_UPLOAD_MB", "20"))
        raw_bp = (os.environ.get("APP_BASE_PATH") or "").strip()
        if raw_bp and raw_bp != "/":
            base_path = "/" + raw_bp.strip("/")
        else:
            base_path = ""
        return cls(
            app_env=os.environ.get("APP_ENV", "development"),
            app_base_path=base_path,
            secret_key=os.environ.get("SECRET_KEY", "dev-insecure-secret-key"),
            database_url=os.environ.get(
                "DATABASE_URL",
                "postgresql://annotator:annotator_dev_pwd@localhost:5432/legal_annotator",
            ),
            data_dir=Path(os.environ.get("DATA_DIR", "/data")),
            session_cookie_secure=_as_bool(os.environ.get("SESSION_COOKIE_SECURE"), False),
            session_ttl_minutes=int(os.environ.get("SESSION_TTL_MINUTES", "30")),
            max_upload_bytes=max_mb * 1024 * 1024,
            show_demo_hint=_as_bool(os.environ.get("SHOW_DEMO_HINT"), True),
            smtp_enabled=_as_bool(os.environ.get("SMTP_ENABLED"), False),
            smtp_host=os.environ.get("SMTP_HOST", "mailpit"),
            smtp_port=int(os.environ.get("SMTP_PORT", "1025")),
            smtp_user=os.environ.get("SMTP_USER", ""),
            smtp_password=os.environ.get("SMTP_PASSWORD", ""),
            smtp_use_tls=_as_bool(os.environ.get("SMTP_USE_TLS"), False),
            smtp_from=os.environ.get("SMTP_FROM", "noreply@law.edu.cn"),
            worker_poll_seconds=float(os.environ.get("WORKER_POLL_SECONDS", "2")),
            backup_retention_days=int(os.environ.get("BACKUP_RETENTION_DAYS", "30")),
        )


settings = Settings.from_env()
