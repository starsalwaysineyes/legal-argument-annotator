"""裁判文书导入、解析、裁判理由调整与管理服务（UC03 / Case.*）。"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from psycopg import Connection
from psycopg.errors import UniqueViolation

from app.infra.parser.doc_extractor import extract_text, parse_case_text
from app.infra.storage import check_upload_bytes
from app.service.common import save_file_record, utcnow, write_audit
from app.service.errors import ApiError


def _fallback_case_no() -> str:
    return f"待补案号-{uuid.uuid4().hex[:8].upper()}"


def import_case_files(
    conn: Connection, actor: dict, files: list[tuple[str, bytes, str]], ip_addr: str = ""
) -> dict[str, Any]:
    if not files or len(files) > 100:
        raise ApiError(400, "VALIDATION_FAILED", "单次请上传 1～100 份文书文件。")
    batch_no = f"B{utcnow().strftime('%Y%m%d%H%M%S')}"
    imported, skipped = [], []
    for fname, data, mime in files:
        try:
            ext = check_upload_bytes(fname, data, {".pdf", ".docx", ".txt"})
            full = extract_text(ext, data)
            parsed = parse_case_text(full, fallback_title=Path(fname).stem)
            if parsed.is_scan:
                skipped.append({"file": fname, "reason": "未提取到有效文字，疑似扫描件图片 PDF，已跳过。"})
                continue
            file_id, _ = save_file_record(conn, "CASE", None, "cases", fname, data, mime or "application/octet-stream")
            case_no = parsed.case_no or _fallback_case_no()
            duplicate = False
            if conn.execute("SELECT 1 FROM case_doc WHERE case_no = %s", (case_no,)).fetchone():
                duplicate = True
                case_no = f"{case_no}-副本-{uuid.uuid4().hex[:4].upper()}"
            row = conn.execute(
                """
                INSERT INTO case_doc (
                    case_no, title, case_type, court, judged_at, full_text, reasoning_text,
                    reasoning_start, reasoning_end, char_count, file_id, batch_no, status, created_by
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PENDING',%s)
                RETURNING case_id, case_no, title, case_type, court, judged_at, char_count, status
                """,
                (
                    case_no, parsed.title, parsed.case_type, parsed.court, parsed.judged_at,
                    parsed.full_text, parsed.reasoning_text, parsed.reasoning_start, parsed.reasoning_end,
                    len(parsed.full_text), file_id, batch_no, actor["user_id"],
                ),
            ).fetchone()
            conn.execute("UPDATE file_store SET owner_id = %s WHERE file_id = %s", (row["case_id"], file_id))
            d = dict(row)
            d["has_reasoning"] = parsed.has_reasoning
            d["duplicate_renamed"] = duplicate
            imported.append(d)
        except Exception as exc:
            skipped.append({"file": fname, "reason": str(exc)})
    write_audit(conn, actor["user_id"], actor["active_role"], "IMPORT_CASES", "batch", batch_no, {"imported": len(imported), "skipped": len(skipped)}, ip_addr)
    return {"batch_no": batch_no, "imported": imported, "skipped": skipped}


def paste_case(conn: Connection, actor: dict, data: dict[str, Any], ip_addr: str = "") -> dict[str, Any]:
    full_text = str(data.get("full_text") or "").strip()
    if len(full_text) < 10:
        raise ApiError(400, "VALIDATION_FAILED", "文书正文至少 10 个字符。")
    parsed = parse_case_text(full_text, fallback_title=str(data.get("title") or "").strip())
    case_no = str(data.get("case_no") or parsed.case_no or _fallback_case_no()).strip()
    title = str(data.get("title") or parsed.title or "未命名裁判文书").strip()[:150]
    case_type = str(data.get("case_type") or parsed.case_type or "未分类").strip()[:60]
    court = str(data.get("court") or parsed.court or "").strip()[:120]
    judged_at = data.get("judged_at") or parsed.judged_at or None
    if judged_at == "":
        judged_at = None
    status = "UNASSIGNED" if data.get("confirm", False) else "PENDING"
    batch_no = f"P{utcnow().strftime('%Y%m%d%H%M%S')}"
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO case_doc (
                    case_no, title, case_type, court, judged_at, full_text, reasoning_text,
                    reasoning_start, reasoning_end, char_count, batch_no, status, created_by
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING *
                """,
                (
                    case_no, title, case_type, court, judged_at, parsed.full_text,
                    parsed.reasoning_text, parsed.reasoning_start, parsed.reasoning_end,
                    len(parsed.full_text), batch_no, status, actor["user_id"],
                ),
            ).fetchone()
    except UniqueViolation:
        raise ApiError(409, "DUPLICATE_CASE_NO", f"案号 {case_no} 已存在，请检查或修改。")
    write_audit(conn, actor["user_id"], actor["active_role"], "PASTE_CASE", "case_doc", row["case_id"], {"case_no": case_no}, ip_addr)
    return dict(row)


def list_cases(
    conn: Connection,
    q: str = "",
    status: str = "",
    case_type: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    conds = ["1=1"]
    params: list[Any] = []
    if q:
        like = f"%{q.strip()}%"
        conds.append("(c.case_no ILIKE %s OR c.title ILIKE %s OR c.court ILIKE %s)")
        params.extend([like, like, like])
    if status in ("PENDING", "UNASSIGNED", "ASSIGNED"):
        conds.append("c.status = %s")
        params.append(status)
    if case_type:
        conds.append("c.case_type = %s")
        params.append(case_type)
    where = " AND ".join(conds)
    total = int(conn.execute(f"SELECT COUNT(*) AS c FROM case_doc c WHERE {where}", params).fetchone()["c"])
    offset = max(0, (page - 1) * page_size)
    rows = conn.execute(
        f"""
        SELECT c.case_id, c.case_no, c.title, c.case_type, c.court, c.judged_at,
               c.char_count, c.reasoning_start, c.reasoning_end, c.batch_no, c.status, c.created_at,
               (SELECT COUNT(*) FROM task_case tc WHERE tc.case_id = c.case_id) AS task_ref_cnt,
               (SELECT COUNT(*) FROM std_annotation sa WHERE sa.case_id = c.case_id) AS std_ref_cnt
          FROM case_doc c
         WHERE {where}
         ORDER BY c.case_id DESC
         LIMIT %s OFFSET %s
        """,
        (*params, page_size, offset),
    ).fetchall()
    types = [r["case_type"] for r in conn.execute("SELECT DISTINCT case_type FROM case_doc ORDER BY case_type").fetchall()]
    return {"items": [dict(r) for r in rows], "total": total, "page": page, "page_size": page_size, "case_types": types}


def get_case(conn: Connection, case_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT c.*, (SELECT COUNT(*) FROM task_case tc WHERE tc.case_id = c.case_id) AS task_ref_cnt
          FROM case_doc c WHERE c.case_id = %s
        """,
        (case_id,),
    ).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "文书不存在。")
    return dict(row)


def update_case(conn: Connection, actor: dict, case_id: int, data: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM case_doc WHERE case_id = %s", (case_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "文书不存在。")
    case_no = str(data.get("case_no") or row["case_no"]).strip()
    title = str(data.get("title") or row["title"]).strip()[:150]
    case_type = str(data.get("case_type") or row["case_type"]).strip()[:60]
    court = str(data.get("court") if data.get("court") is not None else row["court"]).strip()[:120]
    judged_at = data.get("judged_at", row["judged_at"])
    if judged_at == "":
        judged_at = None

    rs = row["reasoning_start"]
    re_pos = row["reasoning_end"]
    rtext = row["reasoning_text"]
    if "reasoning_start" in data or "reasoning_end" in data:
        if row["status"] != "PENDING":
            raise ApiError(409, "TEXT_LOCKED", "文书已确认入库，裁判理由范围已锁定，不可修改。")
        rs = int(data.get("reasoning_start", rs))
        re_pos = int(data.get("reasoning_end", re_pos))
        if rs < 0 or re_pos > len(row["full_text"]) or rs >= re_pos:
            raise ApiError(400, "VALIDATION_FAILED", f"裁判理由范围 [{rs}, {re_pos}) 无效。")
        rtext = row["full_text"][rs:re_pos]

    try:
        with conn.transaction():
            conn.execute(
                """
                UPDATE case_doc
                   SET case_no = %s, title = %s, case_type = %s, court = %s, judged_at = %s,
                       reasoning_start = %s, reasoning_end = %s, reasoning_text = %s
                 WHERE case_id = %s
                """,
                (case_no, title, case_type, court, judged_at, rs, re_pos, rtext, case_id),
            )
    except UniqueViolation:
        raise ApiError(409, "DUPLICATE_CASE_NO", f"案号 {case_no} 已存在。")
    write_audit(conn, actor["user_id"], actor["active_role"], "UPDATE_CASE", "case_doc", case_id, {})
    return get_case(conn, case_id)


def confirm_cases(conn: Connection, actor: dict, case_ids: list[int]) -> dict[str, Any]:
    if not case_ids:
        raise ApiError(400, "VALIDATION_FAILED", "请选择要确认入库的文书。")
    cur = conn.execute(
        "UPDATE case_doc SET status = 'UNASSIGNED' WHERE case_id = ANY(%s) AND status = 'PENDING'",
        ([int(x) for x in case_ids],),
    )
    write_audit(conn, actor["user_id"], actor["active_role"], "CONFIRM_CASES", "case_doc", ",".join(map(str, case_ids)), {"count": cur.rowcount})
    return {"confirmed": cur.rowcount}


def delete_case(conn: Connection, actor: dict, case_id: int) -> None:
    row = conn.execute("SELECT case_id FROM case_doc WHERE case_id = %s", (case_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "文书不存在。")
    ref = conn.execute(
        "SELECT (SELECT COUNT(*) FROM task_case WHERE case_id = %s) + (SELECT COUNT(*) FROM std_annotation WHERE case_id = %s) AS c",
        (case_id, case_id),
    ).fetchone()["c"]
    if int(ref) > 0:
        raise ApiError(409, "CASE_REFERENCED", "该文书已关联标注任务或标准样例，不能删除。")
    conn.execute("DELETE FROM case_doc WHERE case_id = %s", (case_id,))
    write_audit(conn, actor["user_id"], actor["active_role"], "DELETE_CASE", "case_doc", case_id, {})
