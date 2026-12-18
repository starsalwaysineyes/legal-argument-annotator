"""裁判文书导入与管理 API。"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from app.db import get_conn
from app.service import case_service
from app.web.middleware import client_ip, json_body, require_auth, require_roles

bp = Blueprint("cases", __name__)


@bp.get("/cases")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def list_cases():
    with get_conn() as conn:
        return jsonify(
            case_service.list_cases(
                conn,
                q=request.args.get("q", ""),
                status=request.args.get("status", ""),
                case_type=request.args.get("case_type", ""),
                page=int(request.args.get("page", "1")),
                page_size=min(200, int(request.args.get("page_size", "50"))),
            )
        )


@bp.get("/cases/<int:case_id>")
@require_auth
def get_case(case_id: int):
    with get_conn() as conn:
        return jsonify(case_service.get_case(conn, case_id))


@bp.post("/cases/import")
@require_roles("ADMIN", "TEACHER")
def import_cases():
    uploaded = request.files.getlist("files")
    if not uploaded and "file" in request.files:
        uploaded = [request.files["file"]]
    files = [(f.filename or "doc.txt", f.read(), f.mimetype or "") for f in uploaded]
    with get_conn() as conn:
        return jsonify(case_service.import_case_files(conn, g.user, files, client_ip())), 201


@bp.post("/cases/paste")
@require_roles("ADMIN", "TEACHER")
def paste_case():
    with get_conn() as conn:
        return jsonify(case_service.paste_case(conn, g.user, json_body(), client_ip())), 201


@bp.patch("/cases/<int:case_id>")
@require_roles("ADMIN", "TEACHER")
def update_case(case_id: int):
    with get_conn() as conn:
        return jsonify(case_service.update_case(conn, g.user, case_id, json_body()))


@bp.post("/cases/confirm")
@require_roles("ADMIN", "TEACHER")
def confirm_cases():
    data = json_body()
    with get_conn() as conn:
        return jsonify(case_service.confirm_cases(conn, g.user, list(data.get("case_ids") or [])))


@bp.delete("/cases/<int:case_id>")
@require_roles("ADMIN", "TEACHER")
def delete_case(case_id: int):
    with get_conn() as conn:
        case_service.delete_case(conn, g.user, case_id)
    return jsonify({"ok": True})
