"""教学支持（知识点、标准样例、练习作答、评判报告、个人掌握度）API。"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from app.db import get_conn
from app.service import teaching_service
from app.web.middleware import json_body, require_auth, require_roles

bp = Blueprint("teaching", __name__)


@bp.get("/kps")
@require_auth
def list_kps():
    with get_conn() as conn:
        return jsonify(teaching_service.list_kps(conn))


@bp.post("/kps")
@require_roles("ADMIN", "TEACHER")
def create_kp():
    with get_conn() as conn:
        return jsonify(teaching_service.create_kp(conn, g.user, json_body())), 201


@bp.patch("/kps/<int:kp_id>")
@require_roles("ADMIN", "TEACHER")
def update_kp(kp_id: int):
    with get_conn() as conn:
        return jsonify(teaching_service.update_kp(conn, g.user, kp_id, json_body()))


@bp.post("/kps/rules")
@require_roles("ADMIN", "TEACHER")
def upsert_rule():
    with get_conn() as conn:
        return jsonify(teaching_service.upsert_kp_rule(conn, g.user, json_body()))


@bp.delete("/kps/rules/<path:error_key>")
@require_roles("ADMIN", "TEACHER")
def delete_rule(error_key: str):
    with get_conn() as conn:
        teaching_service.delete_kp_rule(conn, error_key)
    return jsonify({"ok": True})


@bp.get("/samples")
@require_auth
def list_samples():
    with get_conn() as conn:
        return jsonify({"items": teaching_service.list_samples(conn, g.user)})


@bp.get("/samples/<int:std_id>")
@require_roles("ADMIN", "TEACHER")
def get_sample(std_id: int):
    with get_conn() as conn:
        return jsonify(teaching_service.get_sample(conn, std_id))


@bp.post("/samples")
@require_roles("ADMIN", "TEACHER")
def create_sample():
    with get_conn() as conn:
        return jsonify(teaching_service.create_sample(conn, g.user, json_body())), 201


@bp.patch("/samples/<int:std_id>/props")
@require_roles("ADMIN", "TEACHER")
def patch_sample_prop(std_id: int):
    with get_conn() as conn:
        return jsonify(teaching_service.patch_sample_prop(conn, std_id, json_body()))


@bp.patch("/samples/<int:std_id>/rels")
@require_roles("ADMIN", "TEACHER")
def patch_sample_rel(std_id: int):
    with get_conn() as conn:
        return jsonify(teaching_service.patch_sample_rel(conn, std_id, json_body()))


@bp.post("/samples/<int:std_id>/<action>")
@require_roles("ADMIN", "TEACHER")
def transition_sample(std_id: int, action: str):
    with get_conn() as conn:
        return jsonify(teaching_service.transition_sample(conn, g.user, std_id, action))


@bp.get("/practice/hub")
@require_auth
def practice_hub():
    with get_conn() as conn:
        return jsonify(teaching_service.list_practice_hub(conn, g.user))


@bp.post("/attempts")
@require_auth
def start_attempt():
    with get_conn() as conn:
        return jsonify(teaching_service.start_attempt(conn, g.user, json_body())), 201


@bp.get("/attempts/<int:attempt_id>")
@require_auth
def get_attempt(attempt_id: int):
    with get_conn() as conn:
        return jsonify(teaching_service.get_attempt(conn, attempt_id, g.user))


@bp.patch("/attempts/<int:attempt_id>/props")
@require_auth
def patch_attempt_prop(attempt_id: int):
    op_id = request.headers.get("X-Client-Op-Id") or None
    with get_conn() as conn:
        return jsonify(teaching_service.patch_attempt_prop(conn, attempt_id, g.user, json_body(), op_id))


@bp.patch("/attempts/<int:attempt_id>/rels")
@require_auth
def patch_attempt_rel(attempt_id: int):
    op_id = request.headers.get("X-Client-Op-Id") or None
    with get_conn() as conn:
        return jsonify(teaching_service.patch_attempt_rel(conn, attempt_id, g.user, json_body(), op_id))


@bp.post("/attempts/<int:attempt_id>/submit-prop")
@require_auth
def submit_attempt_prop(attempt_id: int):
    with get_conn() as conn:
        return jsonify(teaching_service.submit_attempt_prop_part(conn, attempt_id, g.user))


@bp.post("/attempts/<int:attempt_id>/submit")
@require_auth
def submit_attempt(attempt_id: int):
    with get_conn() as conn:
        return jsonify(teaching_service.submit_attempt(conn, attempt_id, g.user, json_body()))


@bp.get("/evaluations/<int:eval_id>")
@require_auth
def get_evaluation(eval_id: int):
    with get_conn() as conn:
        return jsonify(teaching_service.get_evaluation(conn, eval_id, g.user))


@bp.post("/evaluations/<int:eval_id>/question")
@require_auth
def ask_question(eval_id: int):
    data = json_body()
    with get_conn() as conn:
        return jsonify(teaching_service.ask_diff_question(conn, eval_id, g.user, data.get("content", ""))), 201


@bp.get("/mastery/me")
@require_auth
def my_mastery():
    with get_conn() as conn:
        return jsonify(teaching_service.get_personal_mastery(conn, g.user))
