"""本地安全文件存储（Web 根外 /data，UUID 命名，扩展名 + 魔数双校验）。"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.config import settings

MAGIC_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".docx": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
    ".zip": (b"PK\x03\x04",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}


@dataclass(frozen=True)
class StoredFile:
    orig_name: str
    rel_path: str
    mime_type: str
    size_bytes: int
    sha256: str


def check_upload_bytes(filename: str, data: bytes, allowed_exts: set[str]) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in allowed_exts:
        raise ValueError(f"不支持的文件格式（{ext or '无扩展名'}），仅支持：{', '.join(sorted(allowed_exts))}。")
    if len(data) == 0:
        raise ValueError("上传的文件为空。")
    if len(data) > settings.max_upload_bytes:
        mb = settings.max_upload_bytes // (1024 * 1024)
        raise ValueError(f"文件大小超过 {mb} MB 上限。")
    sigs = MAGIC_SIGNATURES.get(ext)
    if sigs and not any(data.startswith(s) for s in sigs):
        raise ValueError(f"文件内容与扩展名 {ext} 不匹配或已损坏。")
    return ext


def save_bytes(subdir: str, orig_name: str, data: bytes, mime_type: str = "application/octet-stream") -> StoredFile:
    ext = Path(orig_name or "").suffix.lower()
    safe_dir = settings.data_dir / subdir
    safe_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{uuid.uuid4().hex}{ext}"
    full = safe_dir / fname
    full.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    return StoredFile(
        orig_name=Path(orig_name).name[:250],
        rel_path=f"{subdir}/{fname}",
        mime_type=mime_type,
        size_bytes=len(data),
        sha256=digest,
    )


def resolve_path(rel_path: str) -> Path:
    base = settings.data_dir.resolve()
    target = (base / rel_path).resolve()
    if not str(target).startswith(str(base)):
        raise ValueError("非法文件路径。")
    return target
