"""端到端 API 集成测试（针对运行中的 Docker Compose 服务 BASE_URL）。"""
from __future__ import annotations

import io
import json
import os
import time
import uuid
import zipfile

import pytest
import requests

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8080").rstrip("/")


class Client:
    def __init__(self):
        self.s = requests.Session()
        self.csrf = ""

    def login(self, account: str, password: str):
        r = self.s.post(f"{BASE}/api/auth/login", json={"account": account, "password": password})
        assert r.status_code == 200, r.text
        data = r.json()
        self.csrf = data["csrf_token"]
        self.s.headers["X-CSRF-Token"] = self.csrf
        return data["user"]

    def req(self, method: str, path: str, **kw):
        return self.s.request(method, f"{BASE}{path}", **kw)


def test_health_and_frontend_assets():
    r = requests.get(f"{BASE}/api/health", timeout=5)
    assert r.status_code == 200 and r.json()["status"] == "ok"
    idx = requests.get(f"{BASE}/", timeout=5)
    assert idx.status_code == 200 and "法律论证标注" in idx.text
    for asset in [
        "/static/css/base.css", "/static/css/app.css",
        "/static/js/main.js", "/static/js/api.js", "/static/js/store.js",
        "/static/js/ui.js", "/static/js/graph.js",
        "/static/js/views/login.js", "/static/js/views/dashboard.js",
        "/static/js/views/prop_editor.js", "/static/js/views/rel_editor.js",
        "/static/js/views/annotate.js", "/static/js/views/adjudicate.js",
        "/static/js/views/guides.js", "/static/js/views/cases.js",
        "/static/js/views/tasks.js", "/static/js/views/teaching.js",
        "/static/js/views/practice.js", "/static/js/views/stats.js",
        "/static/js/views/exports.js", "/static/js/views/admin.js",
    ]:
        ar = requests.get(f"{BASE}{asset}", timeout=5)
        assert ar.status_code == 200, f"missing asset: {asset}"


def test_auth_csrf_role_and_guide_diff():
    # 未登录访问受保护接口
    assert requests.get(f"{BASE}/api/me").status_code == 401
    # CSRF 拦截
    c = Client()
    u = c.login("T001", "Demo1234")
    assert "TEACHER" in u["roles"] and "ADMIN" in u["roles"]
    r_bad = c.s.post(f"{BASE}/api/auth/switch-role", json={"role": "ADMIN"}, headers={"X-CSRF-Token": "bad"})
    assert r_bad.status_code == 403
    assert c.req("POST", "/api/auth/switch-role", json={"role": "ADMIN"}).status_code == 200

    # Mock 一键演示登录 + 模拟邮件箱（SHOW_DEMO_HINT=true）
    dm = requests.post(f"{BASE}/api/auth/demo-login", json={"account": "T002", "role": "JUDGE"})
    assert dm.status_code == 200 and dm.json()["user"]["active_role"] == "JUDGE"
    assert requests.get(f"{BASE}/api/demo/emails").status_code == 200

    # 指南对比 v1.1 vs v1.2
    guides = c.req("GET", "/api/guides").json()["items"]
    v12 = next(g for g in guides if g["version_no"] == "v1.2")
    v11 = next(g for g in guides if g["version_no"] == "v1.1")
    cmp_r = c.req("GET", f"/api/guides/compare?from={v11['version_id']}&to={v12['version_id']}").json()
    added_codes = {x["code"] for x in cmp_r["diff"]["added"]}
    assert "SM-C" in added_codes and "NA-5" in added_codes


def test_full_four_stage_pipeline_and_export():
    teacher = Client(); teacher.login("T001", "Demo1234")
    judge = Client(); judge.login("T002", "Demo1234")
    u1 = Client(); p1 = u1.login("2026004", "Demo1234")  # 赵同学
    u2 = Client(); p2 = u2.login("2026005", "Demo1234")  # 周同学
    outsider = Client(); outsider.login("2026006", "Demo1234")  # 吴同学

    tag = uuid.uuid4().hex[:6].upper()
    case_no = f"（2026）E2E测 {tag} 号"
    text = "本院认为，民法典第五百七十七条规定应当承担违约责任。被告未按期交货。被告辩称遇暴雨。被告未提供证明。故被告构成违约。"
    cr = teacher.req("POST", "/api/cases/paste", json={"case_no": case_no, "title": "E2E测试合同案", "full_text": text, "confirm": True})
    assert cr.status_code == 201, cr.text
    case_id = cr.json()["case_id"]

    guides = teacher.req("GET", "/api/guides").json()["items"]
    v12_id = next(g["version_id"] for g in guides if g["version_no"] == "v1.2")
    gdet = teacher.req("GET", f"/api/guides/{v12_id}").json()
    lmap = {l["code"]: l["label_id"] for l in gdet["labels"]}
    j_id = judge.req("GET", "/api/me").json()["user"]["user_id"]

    tr = teacher.req("POST", "/api/tasks", json={
        "name": f"E2E任务-{tag}",
        "guide_version_id": v12_id,
        "assignments": [{"case_id": case_id, "annotator_ids": [p1["user_id"], p2["user_id"]], "judge_id": j_id}],
        "publish": True,
    })
    assert tr.status_code == 201, tr.text
    task = tr.json()
    task_id = task["task_id"]
    tc_id = task["cases"][0]["tc_id"]

    # 盲标隔离：未分配的吴同学无法访问
    assert outsider.req("GET", f"/api/tc/{tc_id}/props").status_code == 403

    # 两人标注命题（4 条一致 + 1 条重叠校验）
    spans = [
        (5, 25, "GM-L"),  # 民法典第五百七十七条规定应当承担违约责任
        (26, 33, "SF"),   # 被告未按期交货
        (34, 41, "SF"),   # 被告辩称遇暴雨
        (42, 49, "SF"),   # 被告未提供证明
        (50, 57, "SM-N"), # 故被告构成违约
    ]
    for cli in (u1, u2):
        d = cli.req("GET", f"/api/tc/{tc_id}/props").json()
        ver = d["annotation"]["version"]
        # 重叠/非叶子拦截验证（仅对 u1）
        if cli is u1:
            bad = cli.req("PATCH", f"/api/tc/{tc_id}/props", json={"version": ver, "ops": [{"op": "create", "item_kind": "PROP", "char_start": 5, "char_end": 10, "label_id": lmap["GM"]}]})
            assert bad.status_code == 422
        ops = [{"op": "create", "item_kind": "PROP", "char_start": s, "char_end": e, "label_id": lmap[c]} for s, e, c in spans]
        pr = cli.req("PATCH", f"/api/tc/{tc_id}/props", json={"version": ver, "ops": ops})
        assert pr.status_code == 200, pr.text
        ver = pr.json()["version"]
        sr = cli.req("POST", f"/api/tc/{tc_id}/props/submit", json={"version": ver})
        assert sr.status_code == 200, sr.text

    # 命题裁定：一键采纳全部一致项 + 定稿
    ad = judge.req("POST", f"/api/tc/{tc_id}/adjudicate/PROP/adopt-all", json={})
    assert ad.status_code == 200 and ad.json()["adopted"] == 5
    sub_p = judge.req("POST", f"/api/tc/{tc_id}/adjudicate/PROP/submit", json={})
    assert sub_p.status_code == 200 and sub_p.json()["stage"] == "REL_ANNOTATING"

    # 关系标注：含嵌套反对 A(4, A(3, M(1,2)→5)) + 级联删除 409 检验
    for cli in (u1, u2):
        rd = cli.req("GET", f"/api/tc/{tc_id}/rels").json()
        ver = rd["annotation"]["version"]
        pmap = {p["seq_no"]: p["item_id"] for p in rd["props"]}
        r1 = cli.req("PATCH", f"/api/tc/{tc_id}/rels", json={"version": ver, "ops": [{"op": "create", "rel_code": "M", "premise_prop_ids": [pmap[1], pmap[2]], "target_type": "PROP", "target_prop_id": pmap[5]}]})
        assert r1.status_code == 200, r1.text
        ver = r1.json()["version"]
        m_id = r1.json()["rels"][0]["rel_id"]

        r2 = cli.req("PATCH", f"/api/tc/{tc_id}/rels", json={"version": ver, "ops": [{"op": "create", "rel_code": "A", "premise_prop_ids": [pmap[3]], "target_type": "REL", "target_rel_id": m_id}]})
        assert r2.status_code == 200, r2.text
        ver = r2.json()["version"]
        a1_id = next(x["rel_id"] for x in r2.json()["rels"] if x["rel_code"] == "A")

        if cli is u1:
            # 未确认级联删除 M 应返回 409 HAS_DEPENDENTS
            dc = cli.req("PATCH", f"/api/tc/{tc_id}/rels", json={"version": ver, "ops": [{"op": "delete", "rel_id": m_id}]})
            assert dc.status_code == 409 and dc.json()["code"] == "HAS_DEPENDENTS"

        r3 = cli.req("PATCH", f"/api/tc/{tc_id}/rels", json={"version": ver, "ops": [{"op": "create", "rel_code": "A", "premise_prop_ids": [pmap[4]], "target_type": "REL", "target_rel_id": a1_id}]})
        assert r3.status_code == 200, r3.text
        ver = r3.json()["version"]
        assert cli.req("POST", f"/api/tc/{tc_id}/rels/submit", json={"version": ver}).status_code == 200

    # 关系裁定：一键采纳 + 拓扑序定稿
    assert judge.req("POST", f"/api/tc/{tc_id}/adjudicate/REL/adopt-all", json={}).json()["adopted"] == 3
    sub_r = judge.req("POST", f"/api/tc/{tc_id}/adjudicate/REL/submit", json={})
    assert sub_r.status_code == 200 and sub_r.json()["stage"] == "COMPLETED"

    # 异步导出 ZIP 并校验内容
    er = teacher.req("POST", "/api/exports", json={"task_id": task_id, "json": True, "excel": True, "svg": True, "png": True, "include_raw": True})
    assert er.status_code == 202, er.text
    ex_id = er.json()["ex_id"]
    for _ in range(30):
        lst = teacher.req("GET", "/api/exports").json()["items"]
        rec = next(x for x in lst if x["ex_id"] == ex_id)
        if rec["status"] == "DONE":
            break
        assert rec["status"] != "FAILED", rec["error_msg"]
        time.sleep(0.8)
    else:
        pytest.fail("export timed out")

    zr = teacher.req("GET", f"/api/exports/{ex_id}/download")
    assert zr.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zr.content)) as zf:
        names = zf.namelist()
        assert "README.txt" in names and "annotations.xlsx" in names
        jfiles = [n for n in names if n.startswith("json/") and n.endswith(".json")]
        assert len(jfiles) == 1
        assert any(n.endswith(".svg") for n in names)
        assert any(n.endswith(".png") for n in names)
        payload = json.loads(zf.read(jfiles[0]).decode("utf-8"))
        assert payload["guide_version"] == "v1.2"
        assert len(payload["propositions"]) == 5
        assert len(payload["relations"]) == 3
        assert len(payload["raw_annotations_anonymized"]) == 2
        assert payload["raw_annotations_anonymized"][0]["annotator"] == "A1"


def test_practice_two_phase_and_stats():
    stu = Client(); stu.login("2026006", "Demo1234")
    hub = stu.req("GET", "/api/practice/hub").json()
    std_id = hub["free_samples"][0]["std_id"]
    att = stu.req("POST", "/api/attempts", json={"std_id": std_id, "scope": "BOTH", "new_attempt": True}).json()
    att_id = att["attempt"]["attempt_id"]
    # 阶段 1 未提交前不下发标准命题
    assert att["std_props"] == []
    sp = stu.req("POST", f"/api/attempts/{att_id}/submit-prop", json={})
    assert sp.status_code == 200
    # 阶段 2 下发标准命题
    att2 = stu.req("GET", f"/api/attempts/{att_id}").json()
    assert len(att2["std_props"]) > 0
    sub = stu.req("POST", f"/api/attempts/{att_id}/submit", json={})
    assert sub.status_code == 200
    ev = stu.req("GET", f"/api/evaluations/{sub.json()['eval_id']}").json()
    assert len(ev["diffs"]) > 0

    # 教师班级学情
    teacher = Client(); teacher.login("T001", "Demo1234")
    cls = teacher.req("GET", "/api/classes").json()["items"][0]
    st = teacher.req("GET", f"/api/stats/class/{cls['class_id']}").json()
    assert len(st["students"]) >= 6
