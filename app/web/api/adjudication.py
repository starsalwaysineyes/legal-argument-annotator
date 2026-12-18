"""命题/关系裁定与待专家裁决 API。"""
from __future__ import annotations

import io

from flask import Blueprint, g, jsonify, request, send_file

from app.db import get_conn
from app.infra.exporter.report_exporter import export_expert_docx
from app.service import adjudication_service
from app.web.middleware import client_ip, json_body, require_roles

bp = Blueprint("adjudication", __name__)


@bp.get("/adjudication/queue")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def queue():
    with get_conn() as conn:
        return jsonify({"items": adjudication_service.list_judge_queue(conn, g.user)})


@bp.get("/tc/<int:tc_id>/adjudicate/<stage>")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def compare_view(tc_id: int, stage: str):
    with get_conn() as conn:
        return jsonify(adjudication_service.get_compare_view(conn, tc_id, stage.upper(), g.user))


@bp.post("/tc/<int:tc_id>/adjudicate/<stage>/adopt-all")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def adopt_all(tc_id: int, stage: str):
    with get_conn() as conn:
        return jsonify(adjudication_service.adopt_all_same(conn, tc_id, stage.upper(), g.user))


@bp.post("/tc/<int:tc_id>/adjudicate/<stage>/decision")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def decision(tc_id: int, stage: str):
    with get_conn() as conn:
        return jsonify(adjudication_service.apply_decision(conn, tc_id, stage.upper(), g.user, json_body()))


@bp.post("/tc/<int:tc_id>/adjudicate/<stage>/expert")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def refer_expert(tc_id: int, stage: str):
    with get_conn() as conn:
        return jsonify(adjudication_service.refer_expert(conn, tc_id, stage.upper(), g.user, json_body())), 201


@bp.post("/tc/<int:tc_id>/adjudicate/<stage>/submit")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def submit(tc_id: int, stage: str):
    with get_conn() as conn:
        return jsonify(adjudication_service.submit_adjudication(conn, tc_id, stage.upper(), g.user, client_ip()))


@bp.post("/tc/<int:tc_id>/guide-feedback")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def guide_feedback(tc_id: int):
    data = json_body()
    with get_conn() as conn:
        return jsonify(adjudication_service.post_guide_feedback(conn, tc_id, g.user, data.get("content", ""))), 201


@bp.get("/experts")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def list_experts():
    st = request.args.get("status", "")
    with get_conn() as conn:
        return jsonify({"items": adjudication_service.list_expert_cases(conn, st)})


@bp.post("/experts/<int:ec_id>/resolve")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def resolve_expert(ec_id: int):
    with get_conn() as conn:
        return jsonify(adjudication_service.resolve_expert(conn, ec_id, g.user, json_body()))


@bp.get("/experts/export")
@require_roles("ADMIN", "TEACHER", "JUDGE")
def export_experts():
    st = request.args.get("status", "OPEN")
    with get_conn() as conn:
        items = adjudication_service.list_expert_cases(conn, st)
    data = export_expert_docx(items)
    return send_file(io.BytesIO(data), mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document", as_attachment=True, download_name="expert_cases.docx")
