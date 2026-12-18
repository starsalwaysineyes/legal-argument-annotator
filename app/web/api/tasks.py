"""标注任务与进度看板 API。"""
from __future__ import annotations

import io

from flask import Blueprint, g, jsonify, send_file

from app.db import get_conn
from app.infra.exporter.report_exporter import export_assign_excel
from app.service import task_service
from app.web.middleware import client_ip, json_body, require_auth, require_roles

bp = Blueprint("tasks", __name__)


@bp.get("/tasks")
@require_auth
def list_tasks():
    with get_conn() as conn:
        return jsonify({"items": task_service.list_tasks(conn, g.user)})


@bp.post("/tasks")
@require_roles("ADMIN", "TEACHER")
def create_task():
    with get_conn() as conn:
        return jsonify(task_service.create_task(conn, g.user, json_body(), client_ip())), 201


@bp.post("/tasks/auto-assign")
@require_roles("ADMIN", "TEACHER")
def auto_assign():
    with get_conn() as conn:
        return jsonify(task_service.auto_assign_plan(conn, json_body()))


@bp.get("/tasks/<int:task_id>")
@require_auth
def get_task(task_id: int):
    with get_conn() as conn:
        return jsonify(task_service.get_task(conn, task_id, g.user))


@bp.patch("/tasks/<int:task_id>")
@require_roles("ADMIN", "TEACHER")
def update_task(task_id: int):
    with get_conn() as conn:
        return jsonify(task_service.update_task(conn, g.user, task_id, json_body()))


@bp.post("/tasks/<int:task_id>/publish")
@require_roles("ADMIN", "TEACHER")
def publish_task(task_id: int):
    with get_conn() as conn:
        return jsonify(task_service.publish_task(conn, g.user, task_id, client_ip()))


@bp.post("/tasks/<int:task_id>/cases")
@require_roles("ADMIN", "TEACHER")
def add_cases(task_id: int):
    data = json_body()
    with get_conn() as conn:
        return jsonify(task_service.add_cases_to_task(conn, g.user, task_id, list(data.get("assignments") or [])))


@bp.delete("/tasks/<int:task_id>")
@require_roles("ADMIN", "TEACHER")
def delete_task(task_id: int):
    with get_conn() as conn:
        task_service.delete_task(conn, g.user, task_id)
    return jsonify({"ok": True})


@bp.get("/tasks/<int:task_id>/progress")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def progress(task_id: int):
    with get_conn() as conn:
        return jsonify(task_service.get_progress(conn, task_id, g.user))


@bp.get("/tasks/<int:task_id>/assign-export")
@require_roles("ADMIN", "TEACHER")
def assign_export(task_id: int):
    with get_conn() as conn:
        t = task_service.get_task(conn, task_id, g.user)
    rows = [
        {"case_no": c["case_no"], "title": c["title"], "stage": c["stage"], "annotators": [a["name"] for a in c["assignees"]], "judge_name": c.get("judge_name") or ""}
        for c in t["cases"]
    ]
    data = export_assign_excel(t["name"], rows)
    return send_file(io.BytesIO(data), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name=f"task_{task_id}_assign.xlsx")


@bp.post("/tc/<int:tc_id>/reassign")
@require_roles("ADMIN", "TEACHER")
def reassign(tc_id: int):
    data = json_body()
    with get_conn() as conn:
        task_service.reassign_annotator(conn, g.user, tc_id, int(data["old_user_id"]), int(data["new_user_id"]))
    return jsonify({"ok": True})


@bp.post("/tc/<int:tc_id>/remind")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def remind(tc_id: int):
    data = json_body()
    with get_conn() as conn:
        task_service.remind_user(conn, g.user, tc_id, int(data["user_id"]), data.get("note", ""))
    return jsonify({"ok": True, "message": "催办通知已发送。"})
