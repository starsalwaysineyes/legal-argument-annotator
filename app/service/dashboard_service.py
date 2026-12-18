"""按角色聚合的工作台首页数据服务。"""
from __future__ import annotations

from typing import Any

from psycopg import Connection


def get_dashboard(conn: Connection, user: dict) -> dict[str, Any]:
    uid = user["user_id"]
    role = user["active_role"]
    cur_guide = conn.execute(
        "SELECT version_id, version_no, issued_at, change_note FROM guide_version WHERE status = 'CURRENT' LIMIT 1"
    ).fetchone()
    unread = int(conn.execute("SELECT COUNT(*) AS c FROM notification WHERE user_id = %s AND NOT is_read", (uid,)).fetchone()["c"])
    notifs = [
        dict(r)
        for r in conn.execute("SELECT * FROM notification WHERE user_id = %s ORDER BY n_id DESC LIMIT 5", (uid,)).fetchall()
    ]

    # 我的待标注（命题 + 关系）
    my_ann = [
        dict(r)
        for r in conn.execute(
            """
            SELECT tc.tc_id, tc.stage, tc.deadline, c.case_no, c.title, t.name AS task_name, g.version_no,
                   COALESCE(ap.status, 'NOT_STARTED') AS prop_status,
                   COALESCE(ar.status, 'NOT_STARTED') AS rel_status
              FROM task_assignee ta
              JOIN task_case tc ON tc.tc_id = ta.tc_id
              JOIN case_doc c ON c.case_id = tc.case_id
              JOIN task t ON t.task_id = tc.task_id
              JOIN guide_version g ON g.version_id = t.guide_version_id
              LEFT JOIN annotation_prop ap ON ap.tc_id = tc.tc_id AND ap.annotator_id = ta.user_id
              LEFT JOIN annotation_rel ar ON ar.tc_id = tc.tc_id AND ar.annotator_id = ta.user_id
             WHERE ta.user_id = %s
             ORDER BY (tc.stage = 'COMPLETED') ASC, tc.deadline ASC NULLS LAST
             LIMIT 12
            """,
            (uid,),
        ).fetchall()
    ]

    # 我的待裁定
    my_judge = [
        dict(r)
        for r in conn.execute(
            """
            SELECT tc.tc_id, tc.stage, tc.deadline, c.case_no, c.title, t.name AS task_name,
                   (SELECT COUNT(*) FROM expert_case ec WHERE ec.tc_id = tc.tc_id AND ec.status = 'OPEN') AS open_expert_cnt
              FROM task_case tc
              JOIN case_doc c ON c.case_id = tc.case_id
              JOIN task t ON t.task_id = tc.task_id
             WHERE (%s IN ('ADMIN','TEACHER') OR tc.judge_id = %s)
               AND tc.stage IN ('WAIT_PROP_JUDGE','WAIT_REL_JUDGE')
             ORDER BY tc.deadline ASC NULLS LAST
             LIMIT 10
            """,
            (role, uid),
        ).fetchall()
    ]

    # 我的待练习
    my_ex = [
        dict(r)
        for r in conn.execute(
            """
            SELECT e.exercise_id, e.title, e.scope, e.due_at, k.name AS kp_name, c.case_no,
                   (SELECT COUNT(*) FROM attempt a WHERE a.exercise_id = e.exercise_id AND a.student_id = %s AND a.status = 'SUBMITTED') AS done_cnt
              FROM exercise_target et
              JOIN exercise e ON e.exercise_id = et.exercise_id
              JOIN knowledge_point k ON k.kp_id = e.kp_id
              JOIN std_annotation s ON s.std_id = e.std_id
              JOIN case_doc c ON c.case_id = s.case_id
             WHERE et.student_id = %s AND e.status = 'PUBLISHED'
             ORDER BY done_cnt ASC, e.due_at ASC NULLS LAST
             LIMIT 8
            """,
            (uid, uid),
        ).fetchall()
    ]

    counts = {
        "users": int(conn.execute("SELECT COUNT(*) AS c FROM app_user WHERE status = 'ACTIVE'").fetchone()["c"]),
        "cases": int(conn.execute("SELECT COUNT(*) AS c FROM case_doc").fetchone()["c"]),
        "active_tasks": int(conn.execute("SELECT COUNT(*) AS c FROM task WHERE status = 'ACTIVE'").fetchone()["c"]),
        "completed_cases": int(conn.execute("SELECT COUNT(*) AS c FROM task_case WHERE stage = 'COMPLETED'").fetchone()["c"]),
        "open_experts": int(conn.execute("SELECT COUNT(*) AS c FROM expert_case WHERE status = 'OPEN'").fetchone()["c"]),
        "pending_judge": len(my_judge),
        "my_todo_ann": sum(1 for x in my_ann if (x["stage"] == "PROP_ANNOTATING" and x["prop_status"] != "SUBMITTED") or (x["stage"] == "REL_ANNOTATING" and x["rel_status"] != "SUBMITTED")),
        "my_todo_ex": sum(1 for x in my_ex if x["done_cnt"] == 0),
        "unread_notifs": unread,
        "weak_kps": int(conn.execute("SELECT COUNT(*) AS c FROM mastery_record WHERE student_id = %s AND level = 'WEAK'", (uid,)).fetchone()["c"]),
    }

    # 教师/管理员视角的任务总览与最近反馈
    task_overview = []
    recent_feedback = []
    if set(user.get("roles") or []) & {"ADMIN", "TEACHER", "JUDGE"}:
        task_overview = [
            dict(r)
            for r in conn.execute(
                """
                SELECT t.task_id, t.name, t.status, t.due_at, g.version_no,
                       (SELECT COUNT(*) FROM task_case tc WHERE tc.task_id = t.task_id) AS total_cases,
                       (SELECT COUNT(*) FROM task_case tc WHERE tc.task_id = t.task_id AND tc.stage = 'COMPLETED') AS done_cases,
                       (SELECT COUNT(*) FROM task_case tc WHERE tc.task_id = t.task_id AND tc.stage IN ('WAIT_PROP_JUDGE','WAIT_REL_JUDGE')) AS judge_cases
                  FROM task t
                  JOIN guide_version g ON g.version_id = t.guide_version_id
                 ORDER BY (t.status = 'ACTIVE') DESC, t.task_id DESC
                 LIMIT 6
                """
            ).fetchall()
        ]
        recent_feedback = [
            dict(r)
            for r in conn.execute(
                """
                SELECT fm.msg_id, fm.msg_type, fm.content, fm.status, fm.created_at, u.name AS sender_name
                  FROM feedback_message fm
                  JOIN app_user u ON u.user_id = fm.sender_id
                 ORDER BY (fm.status = 'OPEN') DESC, fm.msg_id DESC
                 LIMIT 6
                """
            ).fetchall()
        ]

    # 学生薄弱/待巩固知识点
    weak_kp_list = [
        dict(r)
        for r in conn.execute(
            """
            SELECT k.kp_id, k.kp_code, k.name, m.master_rate, m.level, m.window_correct_cnt, m.window_cnt
              FROM mastery_record m
              JOIN knowledge_point k ON k.kp_id = m.kp_id
             WHERE m.student_id = %s AND m.level IN ('WEAK', 'FAIR')
             ORDER BY m.master_rate ASC NULLS LAST
             LIMIT 6
            """,
            (uid,),
        ).fetchall()
    ]

    return {
        "current_guide": dict(cur_guide) if cur_guide else None,
        "counts": counts,
        "my_annotations": my_ann,
        "my_judgements": my_judge,
        "my_exercises": my_ex,
        "notifications": notifs,
        "task_overview": task_overview,
        "recent_feedback": recent_feedback,
        "weak_kps": weak_kp_list,
    }
