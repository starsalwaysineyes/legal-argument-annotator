"""认证与首页仪表盘 API。"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, make_response, request

from app.config import settings
from app.db import get_conn
from app.service import auth_service, dashboard_service
from app.web.middleware import SESSION_COOKIE, client_ip, json_body, require_auth

bp = Blueprint("auth", __name__)


def _public_user(u: dict) -> dict:
    return {k: v for k, v in u.items() if k != "session_hash"}


def _cookie_path() -> str:
    return (settings.app_base_path + "/") if settings.app_base_path else "/"


def _set_session_cookie(resp, token: str):
    resp.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="Lax",
        secure=settings.session_cookie_secure,
        path=_cookie_path(),
    )
    return resp


@bp.post("/auth/login")
def login():
    data = json_body()
    with get_conn() as conn:
        res = auth_service.login(conn, data.get("account", ""), data.get("password", ""), client_ip())
    resp = make_response(jsonify({"user": _public_user(res["user"]), "csrf_token": res["csrf_token"]}))
    return _set_session_cookie(resp, res["session_token"])


@bp.post("/auth/demo-login")
def demo_login():
    if not settings.show_demo_hint:
        return jsonify({"code": "NOT_FOUND", "message": "当前环境未开启演示模式。"}), 404
    data = json_body()
    with get_conn() as conn:
        res = auth_service.demo_login(conn, data.get("account", ""), data.get("role"), client_ip())
    resp = make_response(jsonify({"user": _public_user(res["user"]), "csrf_token": res["csrf_token"]}))
    return _set_session_cookie(resp, res["session_token"])


@bp.post("/auth/logout")
@require_auth
def logout():
    raw_sid = request.cookies.get(SESSION_COOKIE, "")
    with get_conn() as conn:
        auth_service.logout(conn, raw_sid)
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(SESSION_COOKIE, path=_cookie_path())
    return resp


@bp.get("/me")
@require_auth
def me():
    return jsonify({"user": _public_user(g.user), "csrf_token": g.user["csrf_token"]})


@bp.post("/auth/switch-role")
@require_auth
def switch_role():
    data = json_body()
    with get_conn() as conn:
        updated = auth_service.switch_role(conn, g.user, data.get("role", ""))
    return jsonify({"user": _public_user(updated)})


@bp.post("/auth/change-password")
@require_auth
def change_password():
    data = json_body()
    with get_conn() as conn:
        auth_service.change_password(conn, g.user, data.get("old_password", ""), data.get("new_password", ""), client_ip())
    return jsonify({"ok": True, "message": "密码修改成功。"})


@bp.post("/auth/password-reset/request")
def reset_request():
    data = json_body()
    with get_conn() as conn:
        auth_service.request_password_reset(conn, data.get("email", ""), request.host_url)
    return jsonify({"ok": True, "message": "若该邮箱已注册，我们已发送密码重置邮件，请查收（本地开发可在 Mailpit http://localhost:8025 查看）。"})


@bp.post("/auth/password-reset/confirm")
def reset_confirm():
    data = json_body()
    with get_conn() as conn:
        auth_service.confirm_password_reset(conn, data.get("token", ""), data.get("new_password", ""))
    return jsonify({"ok": True, "message": "密码已重置，请使用新密码登录。"})


@bp.get("/dashboard")
@require_auth
def dashboard():
    with get_conn() as conn:
        return jsonify(dashboard_service.get_dashboard(conn, g.user))
