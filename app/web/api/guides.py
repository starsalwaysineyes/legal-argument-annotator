"""标注指南版本管理 API。"""
from __future__ import annotations

import io

from flask import Blueprint, g, jsonify, request, send_file

from app.db import get_conn
from app.infra.exporter.report_exporter import export_guide_diff_excel
from app.infra.parser.guide_parser import build_template
from app.service import annotation_service, guide_service, teaching_service
from app.web.middleware import client_ip, json_body, require_auth, require_roles

bp = Blueprint("guides", __name__)


@bp.get("/guides")
@require_auth
def list_guides():
    with get_conn() as conn:
        return jsonify({"items": guide_service.list_guides(conn)})


@bp.get("/guides/<int:version_id>")
@require_auth
def get_guide(version_id: int):
    with get_conn() as conn:
        return jsonify(guide_service.get_guide(conn, version_id, g.user["user_id"]))


@bp.get("/guides/<int:version_id>/labels/search")
@require_auth
def search_labels(version_id: int):
    q = request.args.get("q", "")
    with get_conn() as conn:
        return jsonify({"items": annotation_service.search_labels(conn, version_id, q)})


@bp.post("/guides/<int:version_id>/labels/<int:label_id>/read")
@require_auth
def mark_read(version_id: int, label_id: int):
    with get_conn() as conn:
        teaching_service.mark_label_read(conn, g.user, version_id, label_id)
    return jsonify({"ok": True})


@bp.get("/guides/template")
@require_auth
def download_template():
    fmt = request.args.get("fmt", "xlsx")
    data, mime, name = build_template(fmt)
    return send_file(io.BytesIO(data), mimetype=mime, as_attachment=True, download_name=name)


@bp.post("/guides/import/preview")
@require_roles("ADMIN", "TEACHER")
def import_preview():
    f = request.files.get("file")
    if not f:
        return jsonify({"code": "VALIDATION_FAILED", "message": "请选择指南文件（.json / .xlsx / .docx）。"}), 400
    with get_conn() as conn:
        return jsonify(guide_service.import_preview(conn, g.user, f.filename or "guide.json", f.read(), f.mimetype or ""))


@bp.post("/guides/import/confirm")
@require_roles("ADMIN", "TEACHER")
def import_confirm():
    with get_conn() as conn:
        return jsonify(guide_service.confirm_guide(conn, g.user, json_body(), client_ip())), 201


@bp.patch("/guides/<int:version_id>")
@require_roles("ADMIN", "TEACHER")
def update_guide(version_id: int):
    with get_conn() as conn:
        return jsonify(guide_service.update_guide(conn, g.user, version_id, json_body()))


@bp.post("/guides/<int:version_id>/<action>")
@require_roles("ADMIN", "TEACHER")
def transition_guide(version_id: int, action: str):
    with get_conn() as conn:
        return jsonify(guide_service.transition_guide(conn, g.user, version_id, action))


@bp.delete("/guides/<int:version_id>")
@require_roles("ADMIN", "TEACHER")
def delete_guide(version_id: int):
    with get_conn() as conn:
        guide_service.delete_guide(conn, g.user, version_id)
    return jsonify({"ok": True})


@bp.get("/guides/compare")
@require_auth
def compare():
    a = int(request.args.get("from", "0"))
    b = int(request.args.get("to", "0"))
    with get_conn() as conn:
        return jsonify(guide_service.compare_guides(conn, a, b))


@bp.get("/guides/compare/export")
@require_auth
def compare_export():
    a = int(request.args.get("from", "0"))
    b = int(request.args.get("to", "0"))
    with get_conn() as conn:
        res = guide_service.compare_guides(conn, a, b)
    data = export_guide_diff_excel(res["from"]["version_no"], res["to"]["version_no"], res["diff"])
    return send_file(io.BytesIO(data), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name=f"guide_diff_{res['from']['version_no']}_vs_{res['to']['version_no']}.xlsx")
