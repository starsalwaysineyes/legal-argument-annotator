"""HTTP 会话加载、CSRF 校验与 RBAC 装饰器。"""
from __future__ import annotations

import hmac
from functools import wraps

from flask import g, jsonify, request

from app.db import get_conn
from app.service.auth_service import get_session_user

SESSION_COOKIE = "laa_sid"
_CSRF_EXEMPT = {
    "/api/auth/login",
    "/api/auth/demo-login",
    "/api/auth/password-reset/request",
    "/api/auth/password-reset/confirm",
    "/api/health",
}


def client_ip() -> str:
    fwd = request.headers.get("X-Forwarded-For", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.remote_addr or ""


def load_session():
    g.user = None
    if not request.path.startswith("/api/"):
        return
    if request.path in ("/api/health", "/api/auth/login", "/api/auth/demo-login"):
        return
    raw_sid = request.cookies.get(SESSION_COOKIE, "")
    if not raw_sid:
        return
    try:
        with get_conn() as conn:
            g.user = get_session_user(conn, raw_sid)
    except Exception:
        g.user = None


def csrf_protect():
    if not request.path.startswith("/api/"):
        return
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    if request.path in _CSRF_EXEMPT:
        return
    if g.user is None:
        return jsonify({"code": "UNAUTHORIZED", "message": "请先登录。"}), 401
    token = request.headers.get("X-CSRF-Token", "")
    expected = g.user.get("csrf_token", "")
    if not token or not expected or not hmac.compare_digest(token, expected):
        return jsonify({"code": "CSRF_INVALID", "message": "CSRF 令牌无效或缺失，请刷新页面重试。"}), 403


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return jsonify({"code": "UNAUTHORIZED", "message": "请先登录。"}), 401
        return fn(*args, **kwargs)
    return wrapper


def require_roles(*roles: str):
    allowed = set(roles)
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if g.user is None:
                return jsonify({"code": "UNAUTHORIZED", "message": "请先登录。"}), 401
            if not (set(g.user.get("roles") or []) & allowed):
                return jsonify({"code": "FORBIDDEN", "message": "您没有权限执行该操作。"}), 403
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def json_body() -> dict:
    return request.get_json(silent=True) or {}
