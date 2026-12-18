"""Flask 应用工厂（延迟导入以保证 app.domain 可在零外部依赖环境下独立导入）。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any


def create_app():
    from flask import Flask, jsonify, render_template
    from flask.json.provider import DefaultJSONProvider

    from app.config import settings
    from app.db import get_conn
    from app.domain.rule_validator import ValidationError
    from app.domain.stage_machine import StageError
    from app.service.errors import ApiError
    from app.web.api import register_blueprints
    from app.web.middleware import csrf_protect, load_session

    class _AppJSONProvider(DefaultJSONProvider):
        def default(self, o: Any) -> Any:
            if isinstance(o, (datetime, date)):
                return o.isoformat()
            if isinstance(o, Decimal):
                return float(o)
            return super().default(o)

    app = Flask(
        __name__,
        static_folder="web/static",
        template_folder="web/templates",
    )
    app.secret_key = settings.secret_key
    app.config["MAX_CONTENT_LENGTH"] = settings.max_upload_bytes * 5
    app.json = _AppJSONProvider(app)

    app.before_request(load_session)
    app.before_request(csrf_protect)

    register_blueprints(app)

    @app.get("/api/health")
    def health():
        with get_conn() as conn:
            conn.execute("SELECT 1")
        return jsonify({"status": "ok"})

    @app.get("/")
    def index():
        return render_template(
            "index.html",
            base_path=settings.app_base_path,
            show_demo_hint=settings.show_demo_hint,
            session_ttl_minutes=settings.session_ttl_minutes,
        )

    @app.get("/api/demo/emails")
    def demo_emails():
        if not settings.show_demo_hint:
            return jsonify({"code": "NOT_FOUND", "message": "仅在演示模式下可用。"}), 404
        import json as _json
        import urllib.request as _req
        try:
            with _req.urlopen("http://mailpit:8025/api/v1/messages", timeout=3) as resp:
                data = _json.loads(resp.read().decode("utf-8"))
            return jsonify(data)
        except Exception as exc:
            return jsonify({"total": 0, "messages": [], "error": str(exc)})

    @app.errorhandler(ApiError)
    def handle_api_error(err: ApiError):
        body: dict[str, Any] = {"code": err.code, "message": err.message}
        if err.details is not None:
            body["details"] = err.details
        return jsonify(body), err.status

    @app.errorhandler(ValidationError)
    def handle_validation_error(err: ValidationError):
        status = 409 if err.code == "DUPLICATE" else 422
        body: dict[str, Any] = {"code": err.code, "message": err.message}
        if err.details:
            body["details"] = err.details
        return jsonify(body), status

    @app.errorhandler(StageError)
    def handle_stage_error(err: StageError):
        return jsonify({"code": "STAGE_LOCKED", "message": str(err)}), 409

    @app.errorhandler(413)
    def handle_too_large(_err):
        return jsonify({"code": "FILE_TOO_LARGE", "message": "上传内容超过系统大小限制。"}), 413

    @app.errorhandler(404)
    def handle_not_found(_err):
        return jsonify({"code": "NOT_FOUND", "message": "请求的接口或资源不存在。"}), 404

    @app.errorhandler(500)
    def handle_internal_error(_err):
        return jsonify({"code": "INTERNAL_ERROR", "message": "服务器内部错误，请查看服务端日志。"}), 500

    @app.after_request
    def add_security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    return app
