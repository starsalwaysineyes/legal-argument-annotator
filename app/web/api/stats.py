"""班级学情统计与针对性练习 API。"""
from __future__ import annotations

import io

from flask import Blueprint, g, jsonify, request, send_file

from app.db import get_conn
from app.infra.exporter.report_exporter import export_stats_excel
from app.service import stats_service
from app.web.middleware import json_body, require_roles

bp = Blueprint("stats", __name__)


@bp.get("/stats/class/<int:class_id>")
@require_roles("ADMIN", "TEACHER")
def class_stats(class_id: int):
    d_from = request.args.get("from", "")
    d_to = request.args.get("to", "")
    inc = request.args.get("includeFormal", "false").lower() in ("1", "true", "yes")
    with get_conn() as conn:
        return jsonify(stats_service.get_class_stats(conn, g.user, class_id, d_from, d_to, inc))


@bp.get("/stats/class/<int:class_id>/kp/<int:kp_id>")
@require_roles("ADMIN", "TEACHER")
def kp_detail(class_id: int, kp_id: int):
    inc = request.args.get("includeFormal", "false").lower() in ("1", "true", "yes")
    with get_conn() as conn:
        return jsonify(stats_service.get_kp_detail(conn, g.user, class_id, kp_id, inc))


@bp.get("/stats/class/<int:class_id>/export")
@require_roles("ADMIN", "TEACHER")
def class_stats_export(class_id: int):
    d_from = request.args.get("from", "")
    d_to = request.args.get("to", "")
    inc = request.args.get("includeFormal", "false").lower() in ("1", "true", "yes")
    with get_conn() as conn:
        st = stats_service.get_class_stats(conn, g.user, class_id, d_from, d_to, inc)
    data = export_stats_excel(st["class"]["name"], st["kps"], st["students"])
    return send_file(io.BytesIO(data), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name=f"class_{class_id}_stats.xlsx")


@bp.get("/exercises")
@require_roles("ADMIN", "TEACHER")
def list_exercises():
    with get_conn() as conn:
        return jsonify({"items": stats_service.list_exercises(conn, g.user)})


@bp.post("/exercises")
@require_roles("ADMIN", "TEACHER")
def create_exercises():
    with get_conn() as conn:
        return jsonify({"items": stats_service.create_exercises(conn, g.user, json_body())}), 201


@bp.get("/exercises/<int:exercise_id>/results")
@require_roles("ADMIN", "TEACHER")
def exercise_results(exercise_id: int):
    with get_conn() as conn:
        return jsonify({"items": stats_service.get_exercise_results(conn, exercise_id)})


@bp.post("/exercises/<int:exercise_id>/close")
@require_roles("ADMIN", "TEACHER")
def close_exercise(exercise_id: int):
    with get_conn() as conn:
        stats_service.close_exercise(conn, g.user, exercise_id)
    return jsonify({"ok": True})
