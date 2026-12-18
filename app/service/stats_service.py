"""班级学情统计与针对性练习布置服务（Stats.* / Assign.*）。"""
from __future__ import annotations

from typing import Any

from psycopg import Connection

from app.service.common import enqueue_outbox, get_config_int, write_audit
from app.service.errors import ApiError


def _assert_class_access(conn: Connection, user: dict, class_id: int) -> dict[str, Any]:
    cls = conn.execute("SELECT * FROM class_room WHERE class_id = %s", (class_id,)).fetchone()
    if not cls:
        raise ApiError(404, "NOT_FOUND", "教学班不存在。")
    if user["active_role"] != "ADMIN" and cls["teacher_id"] != user["user_id"]:
        raise ApiError(403, "FORBIDDEN", "您不是该教学班的授课教师。")
    return dict(cls)


def get_class_stats(
    conn: Connection,
    user: dict,
    class_id: int,
    date_from: str = "",
    date_to: str = "",
    include_formal: bool = False,
) -> dict[str, Any]:
    cls = _assert_class_access(conn, user, class_id)
    min_samples = get_config_int(conn, "stats_min_class_samples", 5)
    members = conn.execute(
        """
        SELECT u.user_id, u.user_no, u.name
          FROM class_member cm
          JOIN app_user u ON u.user_id = cm.user_id
         WHERE cm.class_id = %s
         ORDER BY u.user_no
        """,
        (class_id,),
    ).fetchall()
    member_ids = [m["user_id"] for m in members]
    if not member_ids:
        return {"class": cls, "kps": [], "students": [], "min_samples": min_samples}

    sources = ["PRACTICE", "FORMAL"] if include_formal else ["PRACTICE"]
    conds = ["s.user_id = ANY(%s)", "s.source_type = ANY(%s)"]
    params: list[Any] = [member_ids, sources]
    if date_from:
        conds.append("s.stat_date >= %s")
        params.append(date_from)
    if date_to:
        conds.append("s.stat_date <= %s")
        params.append(date_to)
    where = " AND ".join(conds)

    kp_agg = conn.execute(
        f"""
        SELECT k.kp_id, k.kp_code, k.name, k.module,
               COALESCE(SUM(s.total_cnt), 0) AS total_cnt,
               COALESCE(SUM(s.correct_cnt), 0) AS correct_cnt
          FROM knowledge_point k
          JOIN stats_daily_summary s ON s.kp_id = k.kp_id
         WHERE {where}
         GROUP BY k.kp_id
        """,
        params,
    ).fetchall()

    kp_rows = []
    for r in kp_agg:
        tot, ok = int(r["total_cnt"]), int(r["correct_cnt"])
        if tot < min_samples:
            rate, level = None, "INSUFFICIENT"
        else:
            rate = round(100.0 * ok / tot, 2)
            level = "MASTERED" if rate >= 80 else ("FAIR" if rate >= 50 else "WEAK")
        kp_rows.append({
            "kp_id": r["kp_id"], "kp_code": r["kp_code"], "name": r["name"], "module": r["module"],
            "total_cnt": tot, "correct_cnt": ok, "rate": rate, "level": level,
        })
    kp_rows.sort(key=lambda x: (x["rate"] is None, x["rate"] if x["rate"] is not None else 999, x["kp_code"]))

    stu_agg = conn.execute(
        f"""
        SELECT s.user_id, COALESCE(SUM(s.total_cnt), 0) AS total_cnt, COALESCE(SUM(s.correct_cnt), 0) AS correct_cnt
          FROM stats_daily_summary s
         WHERE {where}
         GROUP BY s.user_id
        """,
        params,
    ).fetchall()
    smap = {r["user_id"]: (int(r["total_cnt"]), int(r["correct_cnt"])) for r in stu_agg}
    stu_rows = []
    for m in members:
        tot, ok = smap.get(m["user_id"], (0, 0))
        rate = round(100.0 * ok / tot, 2) if tot > 0 else None
        stu_rows.append({"user_id": m["user_id"], "user_no": m["user_no"], "name": m["name"], "total_cnt": tot, "correct_cnt": ok, "rate": rate})
    return {"class": cls, "kps": kp_rows, "students": stu_rows, "min_samples": min_samples}


def get_kp_detail(conn: Connection, user: dict, class_id: int, kp_id: int, include_formal: bool = False) -> dict[str, Any]:
    _assert_class_access(conn, user, class_id)
    kp = conn.execute("SELECT * FROM knowledge_point WHERE kp_id = %s", (kp_id,)).fetchone()
    if not kp:
        raise ApiError(404, "NOT_FOUND", "知识点不存在。")
    sources = ["PRACTICE", "FORMAL"] if include_formal else ["PRACTICE"]
    err_types = [
        dict(r)
        for r in conn.execute(
            """
            SELECT d.diff_type, COUNT(*) AS cnt
              FROM diff_item d
              JOIN evaluation e ON e.eval_id = d.eval_id
              JOIN class_member cm ON cm.user_id = e.user_id AND cm.class_id = %s
             WHERE d.kp_id = %s AND NOT d.is_match AND e.source_type = ANY(%s)
             GROUP BY d.diff_type
             ORDER BY cnt DESC
            """,
            (class_id, kp_id, sources),
        ).fetchall()
    ]
    quotes = [
        dict(r)
        for r in conn.execute(
            """
            SELECT d.quote_snippet, d.std_text, d.my_text, d.diff_type, u.name AS student_name
              FROM diff_item d
              JOIN evaluation e ON e.eval_id = d.eval_id
              JOIN class_member cm ON cm.user_id = e.user_id AND cm.class_id = %s
              JOIN app_user u ON u.user_id = e.user_id
             WHERE d.kp_id = %s AND NOT d.is_match AND e.source_type = ANY(%s)
             ORDER BY e.evaluated_at DESC
             LIMIT 10
            """,
            (class_id, kp_id, sources),
        ).fetchall()
    ]
    weak_students = [
        dict(r)
        for r in conn.execute(
            """
            SELECT u.user_id, u.user_no, u.name,
                   COALESCE(SUM(CASE WHEN d.is_match THEN 1 ELSE 0 END), 0) AS ok_cnt,
                   COUNT(*) AS total_cnt
              FROM diff_item d
              JOIN evaluation e ON e.eval_id = d.eval_id
              JOIN class_member cm ON cm.user_id = e.user_id AND cm.class_id = %s
              JOIN app_user u ON u.user_id = e.user_id
             WHERE d.kp_id = %s AND e.source_type = ANY(%s)
             GROUP BY u.user_id
             ORDER BY (1.0 * SUM(CASE WHEN d.is_match THEN 1 ELSE 0 END) / COUNT(*)) ASC
            """,
            (class_id, kp_id, sources),
        ).fetchall()
    ]
    for ws in weak_students:
        ws["rate"] = round(100.0 * ws["ok_cnt"] / ws["total_cnt"], 2) if ws["total_cnt"] else None
    return {"kp": dict(kp), "error_types": err_types, "quotes": quotes, "students": weak_students}


def list_exercises(conn: Connection, user: dict) -> list[dict]:
    if user["active_role"] == "ADMIN":
        cond, params = "1=1", ()
    else:
        cond, params = "c.teacher_id = %s", (user["user_id"],)
    rows = conn.execute(
        f"""
        SELECT e.*, k.name AS kp_name, c.name AS class_name, cd.case_no, cd.title AS case_title,
               (SELECT COUNT(*) FROM exercise_target et WHERE et.exercise_id = e.exercise_id) AS target_cnt,
               (SELECT COUNT(DISTINCT a.student_id) FROM attempt a WHERE a.exercise_id = e.exercise_id AND a.status = 'SUBMITTED') AS done_cnt
          FROM exercise e
          JOIN knowledge_point k ON k.kp_id = e.kp_id
          JOIN class_room c ON c.class_id = e.class_id
          JOIN std_annotation s ON s.std_id = e.std_id
          JOIN case_doc cd ON cd.case_id = s.case_id
         WHERE {cond}
         ORDER BY e.exercise_id DESC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def create_exercises(conn: Connection, actor: dict, data: dict[str, Any]) -> list[dict]:
    class_id = int(data.get("class_id") or 0)
    kp_id = int(data.get("kp_id") or 0)
    std_ids = [int(x) for x in (data.get("std_ids") or ([data["std_id"]] if data.get("std_id") else []))]
    title_base = str(data.get("title") or "").strip()
    scope = str(data.get("scope") or "BOTH").upper()
    if scope not in ("PROP", "REL", "BOTH"):
        scope = "BOTH"
    due_at = data.get("due_at") or None
    if due_at == "":
        due_at = None
    instruction = str(data.get("instruction") or "").strip()
    publish = bool(data.get("publish", True))

    if not class_id or not kp_id or not std_ids:
        raise ApiError(400, "VALIDATION_FAILED", "教学班、知识点和至少 1 份标准样例为必填。")
    _assert_class_access(conn, actor, class_id)

    target_mode = str(data.get("target_mode") or "ALL").upper()
    if data.get("student_ids"):
        target_ids = [int(x) for x in data["student_ids"]]
    elif target_mode == "THRESHOLD":
        thr = float(data.get("threshold") or 60)
        target_ids = [
            r["user_id"]
            for r in conn.execute(
                """
                SELECT cm.user_id FROM class_member cm
                  LEFT JOIN mastery_record m ON m.student_id = cm.user_id AND m.kp_id = %s
                 WHERE cm.class_id = %s AND (m.master_rate IS NULL OR m.master_rate < %s)
                """,
                (kp_id, class_id, thr),
            ).fetchall()
        ]
    else:
        target_ids = [r["user_id"] for r in conn.execute("SELECT user_id FROM class_member WHERE class_id = %s", (class_id,)).fetchall()]

    if not target_ids:
        raise ApiError(422, "NO_TARGETS", "没有符合条件的目标学生，请调整阈值或勾选名单。")

    created = []
    for idx, sid in enumerate(std_ids, start=1):
        sc = conn.execute("SELECT c.case_no FROM std_annotation s JOIN case_doc c ON c.case_id = s.case_id WHERE s.std_id = %s AND s.status = 'PUBLISHED'", (sid,)).fetchone()
        if not sc:
            continue
        t = title_base or f"专项练习（{sc['case_no']}）"
        if len(std_ids) > 1:
            t = f"{t} - {sc['case_no']}"
        row = conn.execute(
            """
            INSERT INTO exercise (title, kp_id, std_id, class_id, scope, due_at, instruction, status, created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
            """,
            (t[:140], kp_id, sid, class_id, scope, due_at, instruction, "PUBLISHED" if publish else "DRAFT", actor["user_id"]),
        ).fetchone()
        ex_id = int(row["exercise_id"])
        for uid in target_ids:
            conn.execute("INSERT INTO exercise_target (exercise_id, student_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (ex_id, uid))
            if publish:
                enqueue_outbox(conn, "EXERCISE_PUBLISHED", {"exerciseId": ex_id, "title": t, "userId": uid}, dedup_key=f"ex:{ex_id}:{uid}")
        created.append(dict(row))
    write_audit(conn, actor["user_id"], actor["active_role"], "CREATE_EXERCISES", "exercise", ",".join(str(x["exercise_id"]) for x in created), {"count": len(created), "targets": len(target_ids)})
    return created


def get_exercise_results(conn: Connection, exercise_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT u.user_id, u.user_no, u.name,
               (SELECT COUNT(*) FROM attempt a WHERE a.exercise_id = et.exercise_id AND a.student_id = et.student_id AND a.status = 'SUBMITTED') AS submit_cnt,
               (SELECT a.submitted_at FROM attempt a WHERE a.exercise_id = et.exercise_id AND a.student_id = et.student_id AND a.status = 'SUBMITTED' ORDER BY a.attempt_id DESC LIMIT 1) AS last_submitted,
               (SELECT a.is_late FROM attempt a WHERE a.exercise_id = et.exercise_id AND a.student_id = et.student_id AND a.status = 'SUBMITTED' ORDER BY a.attempt_id DESC LIMIT 1) AS is_late,
               (SELECT ev.prop_rate FROM evaluation ev JOIN attempt a ON a.attempt_id = ev.attempt_id WHERE a.exercise_id = et.exercise_id AND a.student_id = et.student_id ORDER BY ev.eval_id DESC LIMIT 1) AS prop_rate,
               (SELECT ev.rel_rate FROM evaluation ev JOIN attempt a ON a.attempt_id = ev.attempt_id WHERE a.exercise_id = et.exercise_id AND a.student_id = et.student_id ORDER BY ev.eval_id DESC LIMIT 1) AS rel_rate
          FROM exercise_target et
          JOIN app_user u ON u.user_id = et.student_id
         WHERE et.exercise_id = %s
         ORDER BY u.user_no
        """,
        (exercise_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def close_exercise(conn: Connection, actor: dict, exercise_id: int) -> None:
    conn.execute("UPDATE exercise SET status = 'CLOSED' WHERE exercise_id = %s", (exercise_id,))
    write_audit(conn, actor["user_id"], actor["active_role"], "CLOSE_EXERCISE", "exercise", exercise_id, {})
