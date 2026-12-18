"""注册全部 REST API 蓝图。"""
from flask import Flask

from app.web.api import (
    adjudication,
    annotations as annotations_api,
    auth,
    cases,
    exports,
    guides,
    stats,
    tasks,
    teaching,
    users,
)


def register_blueprints(app: Flask) -> None:
    for mod in (adjudication, annotations_api, auth, cases, exports, guides, stats, tasks, teaching, users):
        app.register_blueprint(mod.bp, url_prefix="/api")
