"""导出、通知、反馈、审计日志与系统运维 API。"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request, send_file

from app.db import get_conn
from app.service import export_service
from app.web.middleware import json_body, require_auth, require_roles

bp = Blueprint("exports", __name__)


@bp.get("/exports")
@require_roles("ADMIN", "TEACHER")
def list_exports():
    with get_conn() as conn:
        return jsonify({"items": export_service.list_exports(conn, g.user)})


@bp.post("/exports")
@require_roles("ADMIN", "TEACHER")
def create_export():
    with get_conn() as conn:
        rec = export_service.create_export(conn, g.user, json_body())
    return jsonify(rec), 202


@bp.get("/exports/<int:ex_id>/download")
@require_roles("ADMIN", "TEACHER")
def download_export(ex_id: int):
    with get_conn() as conn:
        path, fname = export_service.get_export_file(conn, ex_id)
    return send_file(path, mimetype="application/zip", as_attachment=True, download_name=fname)


@bp.get("/notifications")
@require_auth
def list_notifications():
    unread_only = request.args.get("unread", "false").lower() in ("1", "true")
    with get_conn() as conn:
        return jsonify(export_service.list_notifications(conn, g.user, unread_only))


@bp.post("/notifications/<int:n_id>/read")
@require_auth
def read_one(n_id: int):
    with get_conn() as conn:
        export_service.mark_notification_read(conn, g.user, n_id)
    return jsonify({"ok": True})


@bp.post("/notifications/read-all")
@require_auth
def read_all():
    with get_conn() as conn:
        export_service.mark_notification_read(conn, g.user, None)
    return jsonify({"ok": True})


@bp.get("/feedback")
@require_auth
def list_feedback():
    with get_conn() as conn:
        return jsonify({"items": export_service.list_feedback(conn, g.user)})


@bp.post("/feedback/<int:msg_id>/reply")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def reply_feedback(msg_id: int):
    data = json_body()
    with get_conn() as conn:
        return jsonify(export_service.reply_feedback(conn, g.user, msg_id, data.get("reply", "")))


@bp.get("/admin/audit-logs")
@require_roles("ADMIN")
def audit_logs():
    action = request.args.get("action", "")
    limit = min(500, int(request.args.get("limit", "100")))
    with get_conn() as conn:
        return jsonify({"items": export_service.list_audit_logs(conn, action, limit)})


@bp.get("/admin/config")
@require_roles("ADMIN")
def list_config():
    with get_conn() as conn:
        return jsonify({"items": export_service.list_system_config(conn)})


@bp.patch("/admin/config/<key>")
@require_roles("ADMIN")
def update_config(key: str):
    data = json_body()
    with get_conn() as conn:
        export_service.update_system_config(conn, g.user, key, str(data.get("value", "")))
    return jsonify({"ok": True})


@bp.get("/admin/backups")
@require_roles("ADMIN")
def list_backups():
    with get_conn() as conn:
        return jsonify({"items": export_service.list_backups(conn)})


@bp.post("/admin/backups")
@require_roles("ADMIN")
def trigger_backup():
    with get_conn() as conn:
        return jsonify(export_service.trigger_backup(conn, g.user))
