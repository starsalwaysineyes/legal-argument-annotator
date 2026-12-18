"""导出、通知、反馈、审计日志与备份运维服务（UC11 / UC20–UC24）。"""
from __future__ import annotations

import io
import os
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.domain.notation import format_notations
from app.infra.exporter.data_exporter import EXPORT_README, build_case_json, build_task_excel
from app.infra.exporter.svg_renderer import png_to_jpg, render_svg, svg_to_png
from app.infra.storage import resolve_path
from app.service.common import (
    create_notification,
    enqueue_outbox,
    load_guide_defs,
    load_prop_items,
    load_rel_items,
    save_file_record,
    to_rel_records,
    utcnow,
    write_audit,
)
from app.service.errors import ApiError


def _safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", s).strip("_")[:60] or "case"


def create_export(conn: Connection, actor: dict, data: dict[str, Any]) -> dict[str, Any]:
    task_id = int(data.get("task_id") or 0)
    t = conn.execute("SELECT task_id, name FROM task WHERE task_id = %s", (task_id,)).fetchone()
    if not t:
        raise ApiError(404, "NOT_FOUND", "任务不存在。")
    req_cids = [int(x) for x in (data.get("case_ids") or [])]
    if req_cids:
        tcs = conn.execute(
            "SELECT tc_id, case_id FROM task_case WHERE task_id = %s AND stage = 'COMPLETED' AND case_id = ANY(%s)",
            (task_id, req_cids),
        ).fetchall()
    else:
        tcs = conn.execute(
            "SELECT tc_id, case_id FROM task_case WHERE task_id = %s AND stage = 'COMPLETED'",
            (task_id,),
        ).fetchall()
    if not tcs:
        raise ApiError(422, "NO_COMPLETED_CASES", "所选任务暂无已完成关系裁定的文书可供导出。")

    options = {
        "json": bool(data.get("json", True)),
        "excel": bool(data.get("excel", True)),
        "svg": bool(data.get("svg", True)),
        "png": bool(data.get("png", False)),
        "jpg": bool(data.get("jpg", False)),
        "include_raw": bool(data.get("include_raw", False)),
        "include_guide": bool(data.get("include_guide", True)),
    }
    stamp = utcnow().strftime("%Y%m%d_%H%M%S")
    fname = f"export_{_safe_name(t['name'])}_{stamp}.zip"
    row = conn.execute(
        """
        INSERT INTO export_record (task_id, operator_id, case_ids, options, file_name, status, progress)
        VALUES (%s,%s,%s,%s,%s,'PENDING',0) RETURNING *
        """,
        (task_id, actor["user_id"], Jsonb([r["case_id"] for r in tcs]), Jsonb(options), fname),
    ).fetchone()
    write_audit(conn, actor["user_id"], actor["active_role"], "CREATE_EXPORT", "export_record", row["ex_id"], {"cases": len(tcs), "options": options})
    return dict(row)


def run_export_job(conn: Connection, ex_id: int) -> None:
    rec = conn.execute("SELECT * FROM export_record WHERE ex_id = %s", (ex_id,)).fetchone()
    if not rec:
        return
    try:
        conn.execute("UPDATE export_record SET status = 'RUNNING', progress = 5 WHERE ex_id = %s", (ex_id,))
        conn.commit()

        t = conn.execute(
            "SELECT t.*, g.version_no, g.file_id AS guide_file_id FROM task t JOIN guide_version g ON g.version_id = t.guide_version_id WHERE t.task_id = %s",
            (rec["task_id"],),
        ).fetchone()
        _, _, labels_dict, _ = load_guide_defs(conn, t["guide_version_id"])
        opts = rec["options"] or {}
        cids = list(rec["case_ids"] or [])
        tcs = conn.execute(
            """
            SELECT tc.tc_id, c.case_id, c.case_no, c.title, c.case_type, c.court
              FROM task_case tc
              JOIN case_doc c ON c.case_id = tc.case_id
             WHERE tc.task_id = %s AND tc.stage = 'COMPLETED' AND tc.case_id = ANY(%s)
             ORDER BY c.case_id
            """,
            (rec["task_id"], cids),
        ).fetchall()

        buf = io.BytesIO()
        excel_payload = []
        total = max(1, len(tcs))

        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("README.txt", EXPORT_README)
            for idx, tc in enumerate(tcs, start=1):
                final_items = load_prop_items(conn, "final_prop", tc["tc_id"], labels_dict)
                props_only = [p for p in final_items if p["item_kind"] == "PROP"]
                seq_map = {p["item_id"]: p["seq_no"] for p in props_only}
                final_rels = load_rel_items(conn, "final_rel", tc["tc_id"], seq_map)
                base = _safe_name(tc["case_no"])

                raw_list = None
                if opts.get("include_raw"):
                    raw_list = []
                    aps = conn.execute("SELECT ap_id, annotator_id FROM annotation_prop WHERE tc_id = %s AND status = 'SUBMITTED' ORDER BY annotator_id", (tc["tc_id"],)).fetchall()
                    for a_i, ap in enumerate(aps, start=1):
                        p_items = load_prop_items(conn, "annotation_prop_item", ap["ap_id"], labels_dict)
                        ar = conn.execute("SELECT ar_id FROM annotation_rel WHERE tc_id = %s AND annotator_id = %s AND status = 'SUBMITTED'", (tc["tc_id"], ap["annotator_id"])).fetchone()
                        r_items = load_rel_items(conn, "annotation_rel_item", ar["ar_id"], seq_map) if ar else []
                        r_nots = format_notations(to_rel_records(r_items), seq_map)
                        raw_list.append({
                            "annotator": f"A{a_i}",
                            "propositions": [{"start": x["char_start"], "end": x["char_end"], "label": x["label_code"], "kind": x["item_kind"]} for x in p_items],
                            "relations": [{"type": r["rel_code"], "notation": r_nots.get(r["rel_id"], "")} for r in r_items],
                        })

                if opts.get("json", True):
                    jtxt = build_case_json(dict(tc), t["version_no"], final_items, final_rels, raw_list)
                    zf.writestr(f"json/{base}.json", jtxt)
                excel_payload.append({"case_info": dict(tc), "guide_version": t["version_no"], "final_items": final_items, "final_rels": final_rels})

                if opts.get("svg") or opts.get("png") or opts.get("jpg"):
                    svg_txt = render_svg(props_only, final_rels)
                    if opts.get("svg"):
                        zf.writestr(f"graphs/{base}.svg", svg_txt)
                    png_b = None
                    if opts.get("png") or opts.get("jpg"):
                        png_b = svg_to_png(svg_txt)
                        if opts.get("png"):
                            zf.writestr(f"graphs/{base}.png", png_b)
                    if opts.get("jpg") and png_b is not None:
                        zf.writestr(f"graphs/{base}.jpg", png_to_jpg(png_b))

                prog = min(90, 10 + int(80 * idx / total))
                conn.execute("UPDATE export_record SET progress = %s WHERE ex_id = %s", (prog, ex_id))
                conn.commit()

            if opts.get("excel", True):
                zf.writestr("annotations.xlsx", build_task_excel(excel_payload))

            if opts.get("include_guide") and t["guide_file_id"]:
                gf = conn.execute("SELECT orig_name, rel_path FROM file_store WHERE file_id = %s", (t["guide_file_id"],)).fetchone()
                if gf:
                    p = resolve_path(gf["rel_path"])
                    if p.exists():
                        zf.writestr(f"guide/{gf['orig_name']}", p.read_bytes())

        file_id, _ = save_file_record(conn, "EXPORT", ex_id, "exports", rec["file_name"], buf.getvalue(), "application/zip")
        conn.execute("UPDATE export_record SET status = 'DONE', progress = 100, file_id = %s WHERE ex_id = %s", (file_id, ex_id))
        create_notification(conn, rec["operator_id"], "EXPORT_DONE", "标注结果导出完成", f"压缩包 {rec['file_name']} 已生成，共 {len(tcs)} 份文书，点击前往下载。", "#exports")
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.execute("UPDATE export_record SET status = 'FAILED', error_msg = %s WHERE ex_id = %s", (str(exc)[:1000], ex_id))
        conn.commit()


def list_exports(conn: Connection, user: dict) -> list[dict]:
    cond = "1=1" if user["active_role"] == "ADMIN" else "e.operator_id = %s"
    params = () if user["active_role"] == "ADMIN" else (user["user_id"],)
    rows = conn.execute(
        f"""
        SELECT e.*, t.name AS task_name, u.name AS operator_name, f.size_bytes
          FROM export_record e
          JOIN task t ON t.task_id = e.task_id
          LEFT JOIN app_user u ON u.user_id = e.operator_id
          LEFT JOIN file_store f ON f.file_id = e.file_id
         WHERE {cond}
         ORDER BY e.ex_id DESC LIMIT 50
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_export_file(conn: Connection, ex_id: int) -> tuple[Path, str]:
    row = conn.execute(
        "SELECT e.file_name, e.status, f.rel_path FROM export_record e LEFT JOIN file_store f ON f.file_id = e.file_id WHERE e.ex_id = %s",
        (ex_id,),
    ).fetchone()
    if not row or row["status"] != "DONE" or not row["rel_path"]:
        raise ApiError(404, "NOT_FOUND", "导出文件不存在或尚未生成完成。")
    p = resolve_path(row["rel_path"])
    if not p.exists():
        raise ApiError(404, "FILE_MISSING", "导出文件已过期或被清理。")
    return p, row["file_name"]


# ---------- 通知 / 反馈 / 审计 / 备份 ----------
def list_notifications(conn: Connection, user: dict, unread_only: bool = False) -> dict[str, Any]:
    cond = "user_id = %s AND NOT is_read" if unread_only else "user_id = %s"
    rows = conn.execute(f"SELECT * FROM notification WHERE {cond} ORDER BY n_id DESC LIMIT 100", (user["user_id"],)).fetchall()
    unread = int(conn.execute("SELECT COUNT(*) AS c FROM notification WHERE user_id = %s AND NOT is_read", (user["user_id"],)).fetchone()["c"])
    return {"items": [dict(r) for r in rows], "unread_count": unread}


def mark_notification_read(conn: Connection, user: dict, n_id: int | None = None) -> None:
    if n_id is None:
        conn.execute("UPDATE notification SET is_read = true WHERE user_id = %s", (user["user_id"],))
    else:
        conn.execute("UPDATE notification SET is_read = true WHERE n_id = %s AND user_id = %s", (n_id, user["user_id"]))


def list_feedback(conn: Connection, user: dict) -> list[dict]:
    if user["active_role"] in ("ADMIN", "TEACHER", "JUDGE"):
        cond, params = "1=1", ()
    else:
        cond, params = "fm.sender_id = %s", (user["user_id"],)
    rows = conn.execute(
        f"""
        SELECT fm.*, u.name AS sender_name, u.user_no AS sender_no
          FROM feedback_message fm
          JOIN app_user u ON u.user_id = fm.sender_id
         WHERE {cond}
         ORDER BY (fm.status = 'OPEN') DESC, fm.msg_id DESC LIMIT 100
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def reply_feedback(conn: Connection, actor: dict, msg_id: int, reply: str) -> dict[str, Any]:
    txt = (reply or "").strip()
    if not txt:
        raise ApiError(400, "VALIDATION_FAILED", "回复内容不能为空。")
    row = conn.execute("UPDATE feedback_message SET reply = %s, status = 'REPLIED' WHERE msg_id = %s RETURNING *", (txt, msg_id)).fetchone()
    if not row:
        raise ApiError(404, "NOT_FOUND", "留言不存在。")
    create_notification(conn, row["sender_id"], "FEEDBACK_REPLY", "您的反馈/提问已收到回复", txt[:120], "#notifications")
    return dict(row)


def list_audit_logs(conn: Connection, action: str = "", limit: int = 100) -> list[dict]:
    cond = "a.action ILIKE %s" if action else "1=1"
    params = (f"%{action.strip()}%", limit) if action else (limit,)
    rows = conn.execute(
        f"""
        SELECT a.*, u.name AS user_name, u.user_no
          FROM audit_log a
          LEFT JOIN app_user u ON u.user_id = a.user_id
         WHERE {cond}
         ORDER BY a.log_id DESC LIMIT %s
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def list_system_config(conn: Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM system_config ORDER BY config_key").fetchall()]


def update_system_config(conn: Connection, actor: dict, key: str, value: str) -> None:
    conn.execute("UPDATE system_config SET config_value = %s, updated_at = now() WHERE config_key = %s", (str(value).strip(), key))
    write_audit(conn, actor["user_id"], actor["active_role"], "UPDATE_CONFIG", "system_config", key, {"value": value})


def trigger_backup(conn: Connection, actor: dict) -> dict[str, Any]:
    script = Path(__file__).resolve().parent.parent.parent / "scripts" / "backup.sh"
    try:
        res = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=180, check=True, env=os.environ.copy())
        out_path = res.stdout.strip().splitlines()[-1] if res.stdout.strip() else ""
        size = Path(out_path).stat().st_size if out_path and Path(out_path).exists() else 0
        row = conn.execute(
            "INSERT INTO backup_record (trigger_type, file_path, size_bytes, status, operator_id) VALUES ('MANUAL',%s,%s,'DONE',%s) RETURNING *",
            (out_path, size, actor["user_id"]),
        ).fetchone()
        write_audit(conn, actor["user_id"], actor["active_role"], "BACKUP_MANUAL", "backup_record", row["backup_id"], {"size": size})
        return dict(row)
    except Exception as exc:
        err = getattr(exc, "stderr", "") or str(exc)
        row = conn.execute(
            "INSERT INTO backup_record (trigger_type, file_path, size_bytes, status, error_msg, operator_id) VALUES ('MANUAL','',0,'FAILED',%s,%s) RETURNING *",
            (err[:1000], actor["user_id"]),
        ).fetchone()
        return dict(row)


def list_backups(conn: Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT b.*, u.name AS operator_name FROM backup_record b LEFT JOIN app_user u ON u.user_id = b.operator_id ORDER BY b.backup_id DESC LIMIT 30"
    ).fetchall()
    return [dict(r) for r in rows]
