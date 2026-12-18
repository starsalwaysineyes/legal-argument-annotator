"""标注任务创建、分配、发布、进度看板与催办服务（UC04 / UC05 / Task.*）。"""
from __future__ import annotations

from datetime import date
from typing import Any

from psycopg import Connection
from psycopg.errors import UniqueViolation

from app.domain.assigner import auto_assign
from app.service.common import enqueue_outbox, utcnow, write_audit
from app.service.errors import ApiError


def list_tasks(conn: Connection, user: dict) -> list[dict]:
    role = user["active_role"]
    uid = user["user_id"]
    if role in ("ADMIN", "TEACHER"):
        where, params = "1=1", ()
    elif role == "JUDGE":
        where, params = "EXISTS (SELECT 1 FROM task_case tc WHERE tc.task_id = t.task_id AND tc.judge_id = %s)", (uid,)
    else:
        where, params = "EXISTS (SELECT 1 FROM task_case tc JOIN task_assignee ta ON ta.tc_id = tc.tc_id WHERE tc.task_id = t.task_id AND ta.user_id = %s)", (uid,)

    rows = conn.execute(
        f"""
        SELECT t.task_id, t.name, t.description, t.guide_version_id, g.version_no,
               t.due_at, t.status, t.created_at, u.name AS creator_name,
               (SELECT COUNT(*) FROM task_case tc WHERE tc.task_id = t.task_id) AS total_cases,
               (SELECT COUNT(*) FROM task_case tc WHERE tc.task_id = t.task_id AND tc.stage = 'COMPLETED') AS done_cases,
               (SELECT COUNT(*) FROM task_case tc WHERE tc.task_id = t.task_id AND tc.stage IN ('WAIT_PROP_JUDGE','WAIT_REL_JUDGE')) AS judge_cases
          FROM task t
          JOIN guide_version g ON g.version_id = t.guide_version_id
          LEFT JOIN app_user u ON u.user_id = t.created_by
         WHERE {where}
         ORDER BY t.task_id DESC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def _save_assignments(conn: Connection, task_id: int, assignments: list[dict[str, Any]], due_at: Any) -> None:
    for item in assignments:
        cid = int(item["case_id"])
        judge_id = int(item["judge_id"]) if item.get("judge_id") else None
        ann_ids = [int(u) for u in (item.get("annotator_ids") or [])]
        existing = conn.execute(
            "SELECT tc_id FROM task_case WHERE task_id = %s AND case_id = %s", (task_id, cid)
        ).fetchone()
        if existing:
            tc_id = int(existing["tc_id"])
            conn.execute("UPDATE task_case SET judge_id = %s, deadline = COALESCE(%s, deadline) WHERE tc_id = %s", (judge_id, item.get("deadline") or due_at, tc_id))
            conn.execute("DELETE FROM task_assignee WHERE tc_id = %s", (tc_id,))
        else:
            try:
                with conn.transaction():
                    tc_id = int(
                        conn.execute(
                            "INSERT INTO task_case (task_id, case_id, judge_id, stage, deadline) VALUES (%s,%s,%s,'PROP_ANNOTATING',%s) RETURNING tc_id",
                            (task_id, cid, judge_id, item.get("deadline") or due_at),
                        ).fetchone()["tc_id"]
                    )
            except UniqueViolation:
                raise ApiError(409, "CASE_BUSY", f"文书 #{cid} 已在另一个未完成任务中，不能重复分配。")
        for uid in dict.fromkeys(ann_ids):
            conn.execute("INSERT INTO task_assignee (tc_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (tc_id, uid))


def create_task(conn: Connection, actor: dict, data: dict[str, Any], ip_addr: str = "") -> dict[str, Any]:
    name = str(data.get("name") or "").strip()
    if not name:
        raise ApiError(400, "VALIDATION_FAILED", "请输入任务名称。")
    guide_id = int(data.get("guide_version_id") or 0)
    gv = conn.execute("SELECT version_id, status FROM guide_version WHERE version_id = %s", (guide_id,)).fetchone()
    if not gv or gv["status"] not in ("PUBLISHED", "CURRENT"):
        raise ApiError(400, "INVALID_GUIDE", "请选择一个已发布或当前生效的标注指南版本。")
    due_at = data.get("due_at") or None
    if due_at == "":
        due_at = None
    row = conn.execute(
        """
        INSERT INTO task (name, description, guide_version_id, due_at, status, created_by)
        VALUES (%s, %s, %s, %s, 'DRAFT', %s) RETURNING task_id
        """,
        (name[:100], str(data.get("description") or "").strip(), guide_id, due_at, actor["user_id"]),
    ).fetchone()
    task_id = int(row["task_id"])
    assignments = list(data.get("assignments") or [])
    if assignments:
        _save_assignments(conn, task_id, assignments, due_at)
    write_audit(conn, actor["user_id"], actor["active_role"], "CREATE_TASK", "task", task_id, {"name": name}, ip_addr)
    if data.get("publish"):
        return publish_task(conn, actor, task_id, ip_addr)
    return get_task(conn, task_id, actor)


def auto_assign_plan(conn: Connection, data: dict[str, Any]) -> dict[str, Any]:
    case_ids = [int(x) for x in (data.get("case_ids") or [])]
    ann_ids = [int(x) for x in (data.get("annotator_ids") or [])]
    judge_ids = [int(x) for x in (data.get("judge_ids") or [])]
    per_case = int(data.get("per_case") or 2)
    try:
        plan = auto_assign(case_ids, ann_ids, judge_ids, per_case)
    except ValueError as exc:
        raise ApiError(400, "VALIDATION_FAILED", str(exc))
    return {
        "assignments": [
            {
                "case_id": p.case_id,
                "annotator_ids": list(p.annotator_ids),
                "judge_id": p.judge_id,
                "same_role_warning": p.same_role_warning,
            }
            for p in plan
        ]
    }


def get_task(conn: Connection, task_id: int, user: dict) -> dict[str, Any]:
    t = conn.execute(
        """
        SELECT t.*, g.version_no, u.name AS creator_name
          FROM task t
          JOIN guide_version g ON g.version_id = t.guide_version_id
          LEFT JOIN app_user u ON u.user_id = t.created_by
         WHERE t.task_id = %s
        """,
        (task_id,),
    ).fetchone()
    if t is None:
        raise ApiError(404, "NOT_FOUND", "任务不存在。")
    tcs = conn.execute(
        """
        SELECT tc.tc_id, tc.case_id, c.case_no, c.title, c.case_type, c.char_count,
               tc.judge_id, ju.name AS judge_name, tc.stage, tc.deadline,
               (SELECT COUNT(*) FROM expert_case ec WHERE ec.tc_id = tc.tc_id AND ec.status = 'OPEN') AS open_expert_cnt
          FROM task_case tc
          JOIN case_doc c ON c.case_id = tc.case_id
          LEFT JOIN app_user ju ON ju.user_id = tc.judge_id
         WHERE tc.task_id = %s
         ORDER BY tc.tc_id
        """,
        (task_id,),
    ).fetchall()
    tc_ids = [r["tc_id"] for r in tcs]
    ann_map: dict[int, list[dict]] = {}
    if tc_ids:
        arows = conn.execute(
            """
            SELECT ta.tc_id, u.user_id, u.name, u.user_no,
                   COALESCE(ap.status, 'NOT_STARTED') AS prop_status,
                   COALESCE(ar.status, 'NOT_STARTED') AS rel_status
              FROM task_assignee ta
              JOIN app_user u ON u.user_id = ta.user_id
              LEFT JOIN annotation_prop ap ON ap.tc_id = ta.tc_id AND ap.annotator_id = ta.user_id
              LEFT JOIN annotation_rel ar ON ar.tc_id = ta.tc_id AND ar.annotator_id = ta.user_id
             WHERE ta.tc_id = ANY(%s)
             ORDER BY u.user_no
            """,
            (tc_ids,),
        ).fetchall()
        for a in arows:
            ann_map.setdefault(a["tc_id"], []).append(dict(a))
    items = []
    for r in tcs:
        d = dict(r)
        anns = ann_map.get(r["tc_id"], [])
        # 盲标隔离：普通标注员在未定稿阶段只看自己的明细状态
        if user["active_role"] in ("ANNOTATOR", "STUDENT") and r["stage"] != "COMPLETED":
            d["assignees"] = [a for a in anns if a["user_id"] == user["user_id"]]
            d["assignee_cnt"] = len(anns)
        else:
            d["assignees"] = anns
            d["assignee_cnt"] = len(anns)
        d["same_role_warning"] = any(a["user_id"] == r["judge_id"] for a in anns)
        items.append(d)
    out = dict(t)
    out["cases"] = items
    return out


def update_task(conn: Connection, actor: dict, task_id: int, data: dict[str, Any]) -> dict[str, Any]:
    t = conn.execute("SELECT * FROM task WHERE task_id = %s", (task_id,)).fetchone()
    if t is None:
        raise ApiError(404, "NOT_FOUND", "任务不存在。")
    if "guide_version_id" in data and int(data["guide_version_id"]) != int(t["guide_version_id"]):
        if t["status"] != "DRAFT":
            raise ApiError(409, "GUIDE_LOCKED", "任务发布后不可更改绑定的指南版本（BR1）。")
    name = str(data.get("name") or t["name"]).strip()[:100]
    desc = str(data.get("description") if data.get("description") is not None else t["description"])
    due_at = data.get("due_at", t["due_at"])
    if due_at == "":
        due_at = None
    gvid = int(data.get("guide_version_id") or t["guide_version_id"])
    conn.execute(
        "UPDATE task SET name = %s, description = %s, guide_version_id = %s, due_at = %s WHERE task_id = %s",
        (name, desc, gvid, due_at, task_id),
    )
    if t["status"] == "DRAFT" and "assignments" in data and data["assignments"] is not None:
        conn.execute("DELETE FROM task_case WHERE task_id = %s", (task_id,))
        _save_assignments(conn, task_id, data["assignments"], due_at)
    write_audit(conn, actor["user_id"], actor["active_role"], "UPDATE_TASK", "task", task_id, {})
    return get_task(conn, task_id, actor)


def publish_task(conn: Connection, actor: dict, task_id: int, ip_addr: str = "") -> dict[str, Any]:
    t = conn.execute("SELECT * FROM task WHERE task_id = %s FOR UPDATE", (task_id,)).fetchone()
    if t is None:
        raise ApiError(404, "NOT_FOUND", "任务不存在。")
    if t["status"] != "DRAFT":
        raise ApiError(409, "ALREADY_PUBLISHED", "该任务已发布。")
    tcs = conn.execute("SELECT tc_id, case_id, judge_id FROM task_case WHERE task_id = %s", (task_id,)).fetchall()
    if not tcs:
        raise ApiError(422, "NO_CASES", "发布前请至少添加 1 份文书。")
    for tc in tcs:
        if not tc["judge_id"]:
            raise ApiError(422, "NO_JUDGE", "每份文书必须指定 1 名裁定者。")
        anns = conn.execute("SELECT user_id FROM task_assignee WHERE tc_id = %s", (tc["tc_id"],)).fetchall()
        if not anns:
            raise ApiError(422, "NO_ANNOTATOR", "每份文书至少需要指定 1 名标注员。")
        conn.execute("UPDATE case_doc SET status = 'ASSIGNED' WHERE case_id = %s", (tc["case_id"],))
        for a in anns:
            conn.execute(
                "INSERT INTO annotation_prop (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) ON CONFLICT DO NOTHING",
                (tc["tc_id"], a["user_id"]),
            )
            enqueue_outbox(
                conn,
                "TASK_ASSIGNED",
                {"taskId": task_id, "taskName": t["name"], "tcId": tc["tc_id"], "userId": a["user_id"]},
                dedup_key=f"assign:{tc['tc_id']}:{a['user_id']}",
            )
    conn.execute("UPDATE task SET status = 'ACTIVE' WHERE task_id = %s", (task_id,))
    write_audit(conn, actor["user_id"], actor["active_role"], "PUBLISH_TASK", "task", task_id, {"cases": len(tcs)}, ip_addr)
    return get_task(conn, task_id, actor)


def add_cases_to_task(conn: Connection, actor: dict, task_id: int, assignments: list[dict[str, Any]]) -> dict[str, Any]:
    t = conn.execute("SELECT * FROM task WHERE task_id = %s", (task_id,)).fetchone()
    if t is None:
        raise ApiError(404, "NOT_FOUND", "任务不存在。")
    if t["status"] == "COMPLETED":
        raise ApiError(409, "TASK_COMPLETED", "已完成任务不能追加文书。")
    _save_assignments(conn, task_id, assignments, t["due_at"])
    if t["status"] == "ACTIVE":
        for item in assignments:
            cid = int(item["case_id"])
            conn.execute("UPDATE case_doc SET status = 'ASSIGNED' WHERE case_id = %s", (cid,))
            tc = conn.execute("SELECT tc_id FROM task_case WHERE task_id = %s AND case_id = %s", (task_id, cid)).fetchone()
            for uid in item.get("annotator_ids") or []:
                conn.execute(
                    "INSERT INTO annotation_prop (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) ON CONFLICT DO NOTHING",
                    (tc["tc_id"], int(uid)),
                )
                enqueue_outbox(conn, "TASK_ASSIGNED", {"taskId": task_id, "taskName": t["name"], "tcId": tc["tc_id"], "userId": int(uid)}, dedup_key=f"assign:{tc['tc_id']}:{int(uid)}")
    return get_task(conn, task_id, actor)


def reassign_annotator(conn: Connection, actor: dict, tc_id: int, old_user_id: int, new_user_id: int) -> None:
    tc = conn.execute("SELECT tc_id, task_id, stage FROM task_case WHERE tc_id = %s FOR UPDATE", (tc_id,)).fetchone()
    if tc is None:
        raise ApiError(404, "NOT_FOUND", "任务文书不存在。")
    if tc["stage"] in ("PROP_ANNOTATING",):
        ap = conn.execute("SELECT status FROM annotation_prop WHERE tc_id = %s AND annotator_id = %s", (tc_id, old_user_id)).fetchone()
        if ap and ap["status"] == "SUBMITTED":
            raise ApiError(409, "ALREADY_SUBMITTED", "原标注员已提交命题标注，不可改派。")
        conn.execute("DELETE FROM annotation_prop WHERE tc_id = %s AND annotator_id = %s", (tc_id, old_user_id))
        conn.execute("DELETE FROM task_assignee WHERE tc_id = %s AND user_id = %s", (tc_id, old_user_id))
        conn.execute("INSERT INTO task_assignee (tc_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (tc_id, new_user_id))
        conn.execute("INSERT INTO annotation_prop (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) ON CONFLICT DO NOTHING", (tc_id, new_user_id))
    elif tc["stage"] == "REL_ANNOTATING":
        ar = conn.execute("SELECT status FROM annotation_rel WHERE tc_id = %s AND annotator_id = %s", (tc_id, old_user_id)).fetchone()
        if ar and ar["status"] == "SUBMITTED":
            raise ApiError(409, "ALREADY_SUBMITTED", "原标注员已提交关系标注，不可改派。")
        conn.execute("DELETE FROM annotation_rel WHERE tc_id = %s AND annotator_id = %s", (tc_id, old_user_id))
        conn.execute("DELETE FROM task_assignee WHERE tc_id = %s AND user_id = %s", (tc_id, old_user_id))
        conn.execute("INSERT INTO task_assignee (tc_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (tc_id, new_user_id))
        conn.execute("INSERT INTO annotation_rel (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) ON CONFLICT DO NOTHING", (tc_id, new_user_id))
    else:
        raise ApiError(409, "STAGE_LOCKED", f"当前阶段 {tc['stage']} 不支持改派标注员。")
    write_audit(conn, actor["user_id"], actor["active_role"], "REASSIGN", "task_case", tc_id, {"from": old_user_id, "to": new_user_id})


def delete_task(conn: Connection, actor: dict, task_id: int) -> None:
    t = conn.execute("SELECT task_id, status FROM task WHERE task_id = %s", (task_id,)).fetchone()
    if t is None:
        raise ApiError(404, "NOT_FOUND", "任务不存在。")
    if t["status"] != "DRAFT":
        raise ApiError(409, "NOT_DRAFT", "仅草稿状态的任务允许删除。")
    conn.execute("DELETE FROM task WHERE task_id = %s", (task_id,))
    write_audit(conn, actor["user_id"], actor["active_role"], "DELETE_TASK", "task", task_id, {})


def get_progress(conn: Connection, task_id: int, user: dict) -> dict[str, Any]:
    detail = get_task(conn, task_id, user)
    stage_counts = {
        "PROP_ANNOTATING": 0, "WAIT_PROP_JUDGE": 0, "REL_ANNOTATING": 0, "WAIT_REL_JUDGE": 0, "COMPLETED": 0
    }
    by_person: dict[int, dict[str, Any]] = {}
    now = utcnow()
    for tc in detail["cases"]:
        stage_counts[tc["stage"]] = stage_counts.get(tc["stage"], 0) + 1
        tc["overdue"] = bool(tc["deadline"] and tc["stage"] != "COMPLETED" and tc["deadline"] < now)
        for a in tc["assignees"]:
            p = by_person.setdefault(a["user_id"], {"user_id": a["user_id"], "name": a["name"], "user_no": a["user_no"], "total": 0, "prop_done": 0, "rel_done": 0})
            p["total"] += 1
            if a["prop_status"] == "SUBMITTED" or tc["stage"] in ("REL_ANNOTATING", "WAIT_REL_JUDGE", "COMPLETED"):
                p["prop_done"] += 1
            if a["rel_status"] == "SUBMITTED" or tc["stage"] == "COMPLETED":
                p["rel_done"] += 1
    return {
        "task": detail,
        "stage_counts": stage_counts,
        "by_person": sorted(by_person.values(), key=lambda x: x["user_no"]),
    }


def remind_user(conn: Connection, actor: dict, tc_id: int, target_user_id: int, note: str = "") -> None:
    tc = conn.execute(
        "SELECT tc.tc_id, c.case_no, tc.stage FROM task_case tc JOIN case_doc c ON c.case_id = tc.case_id WHERE tc.tc_id = %s",
        (tc_id,),
    ).fetchone()
    if tc is None:
        raise ApiError(404, "NOT_FOUND", "任务文书不存在。")
    today = date.today()
    try:
        with conn.transaction():
            conn.execute(
                "INSERT INTO remind_log (tc_id, target_user_id, remind_date, sender_id) VALUES (%s,%s,%s,%s)",
                (tc_id, target_user_id, today, actor["user_id"]),
            )
    except UniqueViolation:
        raise ApiError(429, "REMIND_RATE_LIMITED", "今日已就该文书催办过该人员，请明日再试（每人每文书每日限 1 次）。")
    enqueue_outbox(
        conn,
        "REMIND",
        {
            "tcId": tc_id,
            "caseNo": tc["case_no"],
            "stage": tc["stage"],
            "userId": target_user_id,
            "senderName": actor["name"],
            "note": note,
        },
        dedup_key=f"remind:{tc_id}:{target_user_id}:{today.isoformat()}",
    )
    write_audit(conn, actor["user_id"], actor["active_role"], "REMIND", "task_case", tc_id, {"target_user_id": target_user_id})
