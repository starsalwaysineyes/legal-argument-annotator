"""标注指南版本管理、导入解析、对比与发布服务（UC01 / UC02 / UC14）。"""
from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg.errors import UniqueViolation

from app.domain.stage_machine import StageMachine
from app.infra.parser.guide_parser import diff_guides, parse_guide_file
from app.infra.storage import check_upload_bytes
from app.service.common import (
    enqueue_outbox,
    ensure_default_kps,
    load_guide_defs,
    save_file_record,
    utcnow,
    write_audit,
)
from app.service.errors import ApiError


def _is_referenced(conn: Connection, version_id: int) -> bool:
    r = conn.execute(
        """
        SELECT (SELECT COUNT(*) FROM task WHERE guide_version_id = %s)
             + (SELECT COUNT(*) FROM std_annotation WHERE version_id = %s) AS c
        """,
        (version_id, version_id),
    ).fetchone()
    return int(r["c"]) > 0


def _write_guide_body(conn: Connection, version_id: int, labels: list[dict], relations: list[dict]) -> None:
    conn.execute("DELETE FROM label WHERE version_id = %s", (version_id,))
    conn.execute("DELETE FROM guide_relation_type WHERE version_id = %s", (version_id,))
    lmap: dict[str, int] = {}
    pending_parents: list[tuple[int, str]] = []
    for idx, lb in enumerate(labels, start=1):
        code = str(lb.get("code") or "").strip()
        pcode = str(lb.get("parent_code") or "").strip()
        pid = lmap.get(pcode) if pcode else None
        lvl = int(lb.get("level") or (2 if pcode else 1))
        row = conn.execute(
            """
            INSERT INTO label (version_id, category, code, name, level, parent_id,
                               definition, markers, pos_examples, neg_examples, confused_codes, hint, order_no)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING label_id
            """,
            (
                version_id,
                str(lb.get("category") or "PROP").upper(),
                code,
                str(lb.get("name") or "").strip(),
                lvl,
                pid,
                str(lb.get("definition") or ""),
                str(lb.get("markers") or ""),
                str(lb.get("pos_examples") or ""),
                str(lb.get("neg_examples") or ""),
                str(lb.get("confused_codes") or ""),
                str(lb.get("hint") or ""),
                idx,
            ),
        ).fetchone()
        lmap[code] = int(row["label_id"])
        if pcode and pid is None:
            pending_parents.append((int(row["label_id"]), pcode))
    for lid, pcode in pending_parents:
        if pcode in lmap:
            conn.execute("UPDATE label SET parent_id = %s WHERE label_id = %s", (lmap[pcode], lid))

    for idx, rl in enumerate(relations, start=1):
        max_p = rl.get("max_premises")
        if max_p in ("", None):
            max_p = None
        else:
            max_p = int(max_p)
        glyph = str(rl.get("glyph_type") or "SOLID").upper()
        if glyph not in ("SOLID", "HOLLOW", "PLUS", "RECT"):
            glyph = "SOLID"
        conn.execute(
            """
            INSERT INTO guide_relation_type (
                version_id, code, name, min_premises, max_premises, require_mixed_level,
                can_target_rel, is_directed, glyph_type, definition, markers, pos_examples, neg_examples, order_no
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                version_id,
                str(rl.get("code") or "").strip(),
                str(rl.get("name") or "").strip(),
                max(1, int(rl.get("min_premises") or 1)),
                max_p,
                bool(rl.get("require_mixed_level", False)),
                bool(rl.get("can_target_rel", False)),
                bool(rl.get("is_directed", True)),
                glyph,
                str(rl.get("definition") or ""),
                str(rl.get("markers") or ""),
                str(rl.get("pos_examples") or ""),
                str(rl.get("neg_examples") or ""),
                idx,
            ),
        )


def import_preview(conn: Connection, actor: dict, filename: str, data: bytes, mime_type: str = "") -> dict[str, Any]:
    try:
        ext = check_upload_bytes(filename, data, {".json", ".xlsx", ".docx"})
        parsed = parse_guide_file(ext, data)
    except Exception as exc:
        raise ApiError(400, "PARSE_ERROR", str(exc))

    file_id, sf = save_file_record(conn, "GUIDE_DRAFT", actor["user_id"], "guides", filename, data, mime_type or "application/octet-stream")

    latest = conn.execute(
        """
        SELECT version_id, version_no FROM guide_version
         ORDER BY (status = 'CURRENT') DESC, version_id DESC LIMIT 1
        """
    ).fetchone()
    diff = {"added": [], "removed": [], "modified": [], "moved": []}
    base_version = None
    if latest:
        base_version = latest["version_no"]
        _, _, old_labels, _ = load_guide_defs(conn, latest["version_id"])
        diff = diff_guides(old_labels, parsed["labels"])

    dup = conn.execute(
        "SELECT version_id, status FROM guide_version WHERE version_no = %s", (parsed["version_no"],)
    ).fetchone() if parsed["version_no"] else None

    return {
        "file_id": file_id,
        "file_name": sf.orig_name,
        "parsed": parsed,
        "base_version": base_version,
        "diff": diff,
        "existing_version": {
            "version_id": dup["version_id"],
            "status": dup["status"],
            "referenced": _is_referenced(conn, dup["version_id"]),
        } if dup else None,
    }


def confirm_guide(conn: Connection, actor: dict, data: dict[str, Any], ip_addr: str = "") -> dict[str, Any]:
    version_no = str(data.get("version_no") or "").strip()
    if not version_no:
        raise ApiError(400, "VALIDATION_FAILED", "版本号不能为空。")
    change_note = str(data.get("change_note") or "").strip()
    labels = list(data.get("labels") or [])
    relations = list(data.get("relations") or [])
    if not labels:
        raise ApiError(400, "VALIDATION_FAILED", "至少需要包含 1 个标签。")
    publish = bool(data.get("publish", False))
    set_as_current = bool(data.get("set_current", False))
    overwrite = bool(data.get("overwrite", False))
    file_id = data.get("file_id")

    dup = conn.execute("SELECT version_id, status FROM guide_version WHERE version_no = %s", (version_no,)).fetchone()
    if dup:
        if not overwrite:
            raise ApiError(409, "VERSION_EXISTS", f"版本号 {version_no} 已存在，请修改版本号或勾选覆盖未引用版本。")
        if _is_referenced(conn, dup["version_id"]):
            raise ApiError(409, "VERSION_REFERENCED", f"版本号 {version_no} 已被任务或标准样例引用，不可覆盖。")
        version_id = int(dup["version_id"])
        new_status = "CURRENT" if set_as_current else ("PUBLISHED" if publish else "DRAFT")
        if new_status == "CURRENT":
            conn.execute("UPDATE guide_version SET status = 'PUBLISHED' WHERE status = 'CURRENT'")
        conn.execute(
            """
            UPDATE guide_version SET status = %s, change_note = %s, file_id = COALESCE(%s, file_id),
                   issued_at = CASE WHEN %s IN ('PUBLISHED','CURRENT') THEN COALESCE(issued_at, now()) ELSE issued_at END
             WHERE version_id = %s
            """,
            (new_status, change_note, file_id, new_status, version_id),
        )
    else:
        new_status = "CURRENT" if set_as_current else ("PUBLISHED" if publish else "DRAFT")
        if new_status == "CURRENT":
            conn.execute("UPDATE guide_version SET status = 'PUBLISHED' WHERE status = 'CURRENT'")
        try:
            with conn.transaction():
                row = conn.execute(
                    """
                    INSERT INTO guide_version (version_no, status, issued_at, change_note, file_id, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING version_id
                    """,
                    (version_no, new_status, utcnow() if new_status in ("PUBLISHED", "CURRENT") else None, change_note, file_id, actor["user_id"]),
                ).fetchone()
        except UniqueViolation:
            raise ApiError(409, "VERSION_EXISTS", f"版本号 {version_no} 已存在。")
        version_id = int(row["version_id"])

    _write_guide_body(conn, version_id, labels, relations)
    if file_id:
        conn.execute("UPDATE file_store SET owner_type = 'GUIDE', owner_id = %s WHERE file_id = %s", (version_id, int(file_id)))
    ensure_default_kps(conn, labels, relations)

    if new_status in ("PUBLISHED", "CURRENT"):
        enqueue_outbox(
            conn,
            "GUIDE_PUBLISHED",
            {"versionId": version_id, "versionNo": version_no, "changeNote": change_note},
            dedup_key=f"guide:pub:{version_id}:{new_status}",
        )
    write_audit(conn, actor["user_id"], actor["active_role"], "CONFIRM_GUIDE", "guide_version", version_id, {"version_no": version_no, "status": new_status}, ip_addr)
    return get_guide(conn, version_id)


def list_guides(conn: Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT g.version_id, g.version_no, g.status, g.issued_at, g.change_note, g.file_id, g.created_at,
               u.name AS creator_name,
               (SELECT COUNT(*) FROM label l WHERE l.version_id = g.version_id AND l.category = 'PROP') AS prop_label_cnt,
               (SELECT COUNT(*) FROM label l WHERE l.version_id = g.version_id AND l.category = 'NON_ARG') AS na_label_cnt,
               (SELECT COUNT(*) FROM guide_relation_type r WHERE r.version_id = g.version_id) AS rel_type_cnt,
               ((SELECT COUNT(*) FROM task t WHERE t.guide_version_id = g.version_id)
                + (SELECT COUNT(*) FROM std_annotation s WHERE s.version_id = g.version_id)) AS ref_cnt
          FROM guide_version g
          LEFT JOIN app_user u ON u.user_id = g.created_by
         ORDER BY (g.status = 'CURRENT') DESC, g.version_id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_guide(conn: Connection, version_id: int, user_id: int | None = None) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT g.*, u.name AS creator_name,
               ((SELECT COUNT(*) FROM task t WHERE t.guide_version_id = g.version_id)
                + (SELECT COUNT(*) FROM std_annotation s WHERE s.version_id = g.version_id)) AS ref_cnt
          FROM guide_version g
          LEFT JOIN app_user u ON u.user_id = g.created_by
         WHERE g.version_id = %s
        """,
        (version_id,),
    ).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "指南版本不存在。")
    _, _, labels, relations = load_guide_defs(conn, version_id)
    read_ids: list[int] = []
    if user_id is not None:
        read_ids = [
            int(r["label_id"])
            for r in conn.execute(
                "SELECT label_id FROM label_read_progress WHERE user_id = %s AND version_id = %s",
                (user_id, version_id),
            ).fetchall()
        ]
    d = dict(row)
    d["labels"] = labels
    d["relations"] = relations
    d["read_label_ids"] = read_ids
    return d


def update_guide(conn: Connection, actor: dict, version_id: int, data: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM guide_version WHERE version_id = %s", (version_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "指南版本不存在。")
    referenced = _is_referenced(conn, version_id)
    change_note = data.get("change_note", row["change_note"])
    conn.execute("UPDATE guide_version SET change_note = %s WHERE version_id = %s", (change_note, version_id))

    if "labels" in data or "relations" in data:
        if referenced:
            raise ApiError(409, "VERSION_REFERENCED", "该指南已被任务或标准样例引用，不能修改标签或关系定义（仅可修改版本说明）。")
        _, _, cur_l, cur_r = load_guide_defs(conn, version_id)
        new_l = data.get("labels", cur_l)
        new_r = data.get("relations", cur_r)
        _write_guide_body(conn, version_id, new_l, new_r)
        ensure_default_kps(conn, new_l, new_r)
    write_audit(conn, actor["user_id"], actor["active_role"], "UPDATE_GUIDE", "guide_version", version_id, {})
    return get_guide(conn, version_id)


def transition_guide(conn: Connection, actor: dict, version_id: int, action: str) -> dict[str, Any]:
    row = conn.execute("SELECT version_id, version_no, status, change_note FROM guide_version WHERE version_id = %s", (version_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "指南版本不存在。")
    cur = row["status"]
    if action == "publish":
        target = "PUBLISHED"
        if cur != "DRAFT" and not StageMachine.can_transition_guide(cur, target):
            raise ApiError(409, "INVALID_TRANSITION", f"当前状态 {cur} 不能发布。")
        conn.execute("UPDATE guide_version SET status = 'PUBLISHED', issued_at = COALESCE(issued_at, now()) WHERE version_id = %s", (version_id,))
        enqueue_outbox(conn, "GUIDE_PUBLISHED", {"versionId": version_id, "versionNo": row["version_no"], "changeNote": row["change_note"]}, dedup_key=f"guide:pub:{version_id}:PUBLISHED")
    elif action == "set_current":
        if cur == "DISABLED":
            raise ApiError(409, "INVALID_TRANSITION", "已停用的指南版本不能直接设为当前版本，请先启用。")
        if cur == "DRAFT":
            conn.execute("UPDATE guide_version SET issued_at = COALESCE(issued_at, now()) WHERE version_id = %s", (version_id,))
        conn.execute("UPDATE guide_version SET status = 'PUBLISHED' WHERE status = 'CURRENT'")
        conn.execute("UPDATE guide_version SET status = 'CURRENT' WHERE version_id = %s", (version_id,))
    elif action == "disable":
        if cur == "CURRENT":
            raise ApiError(409, "CANNOT_DISABLE_CURRENT", "不能停用当前生效版本，请先将其他版本设为当前版本。")
        if not StageMachine.can_transition_guide(cur, "DISABLED"):
            raise ApiError(409, "INVALID_TRANSITION", f"当前状态 {cur} 不能停用。")
        conn.execute("UPDATE guide_version SET status = 'DISABLED' WHERE version_id = %s", (version_id,))
    elif action == "enable":
        if cur != "DISABLED":
            raise ApiError(409, "INVALID_TRANSITION", "仅已停用版本可重新启用。")
        conn.execute("UPDATE guide_version SET status = 'PUBLISHED' WHERE version_id = %s", (version_id,))
    else:
        raise ApiError(400, "VALIDATION_FAILED", "未知状态操作。")
    write_audit(conn, actor["user_id"], actor["active_role"], f"GUIDE_{action.upper()}", "guide_version", version_id, {"version_no": row["version_no"]})
    return get_guide(conn, version_id)


def delete_guide(conn: Connection, actor: dict, version_id: int) -> None:
    row = conn.execute("SELECT version_id, status FROM guide_version WHERE version_id = %s", (version_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "指南版本不存在。")
    if row["status"] != "DRAFT":
        raise ApiError(409, "NOT_DRAFT", "仅草稿状态的指南版本允许删除。")
    if _is_referenced(conn, version_id):
        raise ApiError(409, "VERSION_REFERENCED", "该指南已被引用，无法删除。")
    conn.execute("DELETE FROM guide_version WHERE version_id = %s", (version_id,))
    write_audit(conn, actor["user_id"], actor["active_role"], "DELETE_GUIDE", "guide_version", version_id, {})


def compare_guides(conn: Connection, from_id: int, to_id: int) -> dict[str, Any]:
    ga = conn.execute("SELECT version_id, version_no FROM guide_version WHERE version_id = %s", (from_id,)).fetchone()
    gb = conn.execute("SELECT version_id, version_no FROM guide_version WHERE version_id = %s", (to_id,)).fetchone()
    if not ga or not gb:
        raise ApiError(404, "NOT_FOUND", "对比的指南版本不存在。")
    _, _, la, _ = load_guide_defs(conn, from_id)
    _, _, lb, _ = load_guide_defs(conn, to_id)
    return {"from": dict(ga), "to": dict(gb), "diff": diff_guides(la, lb)}
