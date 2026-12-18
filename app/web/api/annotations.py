"""正式命题标注、关系标注与论证图布局 API。"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from app.db import get_conn
from app.service import annotation_service
from app.web.middleware import client_ip, json_body, require_auth

bp = Blueprint("annotations", __name__)


@bp.get("/tc/<int:tc_id>/props")
@require_auth
def get_props(tc_id: int):
    with get_conn() as conn:
        return jsonify(annotation_service.get_prop_draft(conn, tc_id, g.user))


@bp.patch("/tc/<int:tc_id>/props")
@require_auth
def patch_props(tc_id: int):
    op_id = request.headers.get("X-Client-Op-Id") or None
    with get_conn() as conn:
        return jsonify(annotation_service.patch_prop(conn, tc_id, g.user, json_body(), op_id))


@bp.post("/tc/<int:tc_id>/props/submit")
@require_auth
def submit_props(tc_id: int):
    data = json_body()
    version = int(data.get("version") or 0)
    with get_conn() as conn:
        status, body = annotation_service.submit_prop(conn, tc_id, g.user, version, client_ip())
    return jsonify(body), status


@bp.get("/tc/<int:tc_id>/rels")
@require_auth
def get_rels(tc_id: int):
    with get_conn() as conn:
        return jsonify(annotation_service.get_rel_draft(conn, tc_id, g.user))


@bp.patch("/tc/<int:tc_id>/rels")
@require_auth
def patch_rels(tc_id: int):
    op_id = request.headers.get("X-Client-Op-Id") or None
    with get_conn() as conn:
        return jsonify(annotation_service.patch_rel(conn, tc_id, g.user, json_body(), op_id))


@bp.post("/tc/<int:tc_id>/rels/submit")
@require_auth
def submit_rels(tc_id: int):
    data = json_body()
    version = int(data.get("version") or 0)
    with get_conn() as conn:
        return jsonify(annotation_service.submit_rel(conn, tc_id, g.user, version, client_ip()))


@bp.post("/tc/<int:tc_id>/message")
@require_auth
def post_message(tc_id: int):
    data = json_body()
    with get_conn() as conn:
        return jsonify(annotation_service.post_rel_message(conn, tc_id, g.user, data.get("content", ""))), 201


@bp.put("/graph/layout/<scope_type>/<int:ref_id>")
@require_auth
def save_layout(scope_type: str, ref_id: int):
    data = json_body()
    with get_conn() as conn:
        annotation_service.save_layout(conn, g.user, scope_type.upper(), ref_id, data.get("positions") or {})
    return jsonify({"ok": True})


@bp.post("/graph/auto-layout/<scope_type>/<int:ref_id>")
@require_auth
def auto_layout(scope_type: str, ref_id: int):
    with get_conn() as conn:
        pos = annotation_service.compute_layout_api(conn, scope_type.upper(), ref_id)
    return jsonify({"positions": pos})
