"""人员与教学班管理 API。"""
from __future__ import annotations

import io

from flask import Blueprint, g, jsonify, request, send_file

from app.db import get_conn
from app.infra.exporter.report_exporter import build_user_import_template
from app.service import user_service
from app.web.middleware import client_ip, json_body, require_auth, require_roles

bp = Blueprint("users", __name__)


@bp.get("/users")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def list_users():
    q = request.args.get("q", "")
    role = request.args.get("role", "")
    status = request.args.get("status", "")
    page = int(request.args.get("page", "1"))
    page_size = min(200, int(request.args.get("page_size", "50")))
    with get_conn() as conn:
        return jsonify(user_service.list_users(conn, q, role, status, page, page_size))


@bp.post("/users")
@require_roles("ADMIN")
def create_user():
    with get_conn() as conn:
        res = user_service.create_user(conn, g.user, json_body(), client_ip())
    return jsonify(res), 201


@bp.patch("/users/<int:user_id>")
@require_roles("ADMIN")
def update_user(user_id: int):
    with get_conn() as conn:
        res = user_service.update_user(conn, g.user, user_id, json_body(), client_ip())
    return jsonify(res)


@bp.post("/users/<int:user_id>/reset-password")
@require_roles("ADMIN")
def reset_password(user_id: int):
    with get_conn() as conn:
        res = user_service.reset_user_password(conn, g.user, user_id)
    return jsonify(res)


@bp.get("/users/import-template")
@require_roles("ADMIN")
def import_template():
    data = build_user_import_template()
    return send_file(io.BytesIO(data), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name="users_import_template.xlsx")


@bp.post("/users/import")
@require_roles("ADMIN")
def import_users():
    f = request.files.get("file")
    if not f:
        return jsonify({"code": "VALIDATION_FAILED", "message": "请选择 Excel 文件。"}), 400
    with get_conn() as conn:
        res = user_service.import_users_xlsx(conn, g.user, f.read(), client_ip())
    return jsonify(res)


@bp.get("/classes")
@require_auth
def list_classes():
    with get_conn() as conn:
        return jsonify({"items": user_service.list_classes(conn, g.user)})


@bp.post("/classes")
@require_roles("ADMIN", "TEACHER")
def create_class():
    with get_conn() as conn:
        return jsonify(user_service.create_class(conn, g.user, json_body())), 201


@bp.get("/classes/<int:class_id>/members")
@require_roles("ADMIN", "TEACHER")
def class_members(class_id: int):
    with get_conn() as conn:
        return jsonify({"items": user_service.get_class_members(conn, class_id)})


@bp.post("/classes/<int:class_id>/members")
@require_roles("ADMIN", "TEACHER")
def add_member(class_id: int):
    data = json_body()
    with get_conn() as conn:
        user_service.add_class_member(conn, class_id, int(data["user_id"]))
    return jsonify({"ok": True})


@bp.delete("/classes/<int:class_id>/members/<int:user_id>")
@require_roles("ADMIN", "TEACHER")
def remove_member(class_id: int, user_id: int):
    with get_conn() as conn:
        user_service.remove_class_member(conn, class_id, user_id)
    return jsonify({"ok": True})


@bp.post("/classes/join")
@require_auth
def join_class():
    data = json_body()
    with get_conn() as conn:
        return jsonify(user_service.join_class_by_code(conn, g.user, data.get("invite_code", "")))
