"""验证 app/domain/ 纯度：零 Flask / psycopg / 第三方基础设施依赖（设计文档 ADR-01）。"""
from __future__ import annotations

import ast
from pathlib import Path

DOMAIN_DIR = Path(__file__).resolve().parent.parent / "app" / "domain"
FORBIDDEN = {
    "flask", "psycopg", "psycopg_pool", "gunicorn", "requests",
    "argon2", "docx", "openpyxl", "pdfplumber", "cairosvg", "PIL", "dotenv",
}


def test_domain_has_no_infra_imports():
    py_files = sorted(DOMAIN_DIR.glob("*.py"))
    assert py_files, "app/domain should contain python modules"
    violations = []
    for pf in py_files:
        tree = ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN:
                        violations.append(f"{pf.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN or node.module.startswith(("app.infra", "app.web", "app.service", "app.db", "app.config")):
                    violations.append(f"{pf.name}: from {node.module}")
    assert not violations, "Domain purity violated:\n" + "\n".join(violations)
