"""人员与教学班管理服务（UC19 / User.* / Class.*）。"""
from __future__ import annotations

import io
from typing import Any

from openpyxl import load_workbook
from psycopg import Connection
from psycopg.errors import UniqueViolation

from app.infra.security import generate_invite_code, generate_temp_password, hash_password
from app.service.common import enqueue_outbox, write_audit
from app.service.errors import ApiError

VALID_ROLES = {"ADMIN", "TEACHER", "ANNOTATOR", "STUDENT", "JUDGE"}


def list_users(
    conn: Connection,
    q: str = "",
    role: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    conds = ["1=1"]
    params: list[Any] = []
    if q:
        conds.append("(u.name ILIKE %s OR u.user_no ILIKE %s OR u.email ILIKE %s)")
        like = f"%{q.strip()}%"
        params.extend([like, like, like])
    if status in ("ACTIVE", "DISABLED"):
        conds.append("u.status = %s")
        params.append(status)
    if role in VALID_ROLES:
        conds.append("EXISTS (SELECT 1 FROM user_role ur WHERE ur.user_id = u.user_id AND ur.role_code = %s)")
        params.append(role)
    where = " AND ".join(conds)
    total = int(conn.execute(f"SELECT COUNT(*) AS c FROM app_user u WHERE {where}", params).fetchone()["c"])
    offset = max(0, (page - 1) * page_size)
    rows = conn.execute(
        f"""
        SELECT u.user_id, u.user_no, u.name, u.email, u.status, u.must_change_pwd, u.created_at,
               COALESCE(array_agg(ur.role_code ORDER BY ur.role_code) FILTER (WHERE ur.role_code IS NOT NULL), ARRAY[]::varchar[]) AS roles
          FROM app_user u
          LEFT JOIN user_role ur ON ur.user_id = u.user_id
         WHERE {where}
         GROUP BY u.user_id
         ORDER BY u.user_id
         LIMIT %s OFFSET %s
        """,
        (*params, page_size, offset),
    ).fetchall()
    return {"items": [dict(r) for r in rows], "total": total, "page": page, "page_size": page_size}


def create_user(conn: Connection, actor: dict, data: dict[str, Any], ip_addr: str = "") -> dict[str, Any]:
    user_no = str(data.get("user_no") or "").strip()
    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    roles = [str(r).strip().upper() for r in (data.get("roles") or []) if str(r).strip().upper() in VALID_ROLES]
    if not user_no or not name or not email:
        raise ApiError(400, "VALIDATION_FAILED", "学工号、姓名、邮箱均为必填项。")
    if not roles:
        raise ApiError(400, "VALIDATION_FAILED", "请至少选择一个有效角色。")
    temp_pwd = str(data.get("password") or "").strip() or generate_temp_password(10)
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO app_user (user_no, name, email, pwd_hash, status, must_change_pwd)
                VALUES (%s, %s, %s, %s, 'ACTIVE', true) RETURNING user_id
                """,
                (user_no, name, email, hash_password(temp_pwd)),
            ).fetchone()
    except UniqueViolation:
        raise ApiError(409, "DUPLICATE", "学工号或邮箱已存在。")
    uid = int(row["user_id"])
    for rc in roles:
        conn.execute("INSERT INTO user_role (user_id, role_code) VALUES (%s, %s) ON CONFLICT DO NOTHING", (uid, rc))
    class_id = data.get("class_id")
    if class_id:
        conn.execute(
            "INSERT INTO class_member (class_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (int(class_id), uid),
        )
    enqueue_outbox(
        conn,
        "SEND_EMAIL",
        {
            "to": email,
            "subject": "【法律论证标注系统】账号开通通知",
            "body": f"{name} 您好：\n\n管理员已为您开通账号。\n登录账号：{user_no}\n初始临时密码：{temp_pwd}\n请首次登录后及时修改密码。",
        },
    )
    write_audit(conn, actor["user_id"], actor["active_role"], "CREATE_USER", "app_user", uid, {"user_no": user_no, "roles": roles}, ip_addr)
    return {"user_id": uid, "user_no": user_no, "name": name, "email": email, "roles": roles, "temp_password": temp_pwd}


def import_users_xlsx(conn: Connection, actor: dict, data: bytes, ip_addr: str = "") -> dict[str, Any]:
    wb = load_workbook(io.BytesIO(data), data_only=True)
    ws = wb.active
    cls_map = {r["name"]: r["class_id"] for r in conn.execute("SELECT class_id, name FROM class_room").fetchall()}
    created, failed = [], []
    for idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not row or not any(row):
            continue
        vals = [str(v).strip() if v is not None else "" for v in row]
        while len(vals) < 5:
            vals.append("")
        name, user_no, email, role_str, cls_name = vals[:5]
        roles = [r.strip().upper() for r in role_str.replace("，", ",").split(",") if r.strip()]
        try:
            res = create_user(
                conn,
                actor,
                {
                    "name": name,
                    "user_no": user_no,
                    "email": email,
                    "roles": roles,
                    "class_id": cls_map.get(cls_name),
                },
                ip_addr,
            )
            created.append({"row": idx, "user_no": res["user_no"], "name": res["name"], "temp_password": res["temp_password"]})
        except ApiError as exc:
            failed.append({"row": idx, "user_no": user_no, "name": name, "reason": exc.message})
    return {"created": created, "failed": failed}


def update_user(conn: Connection, actor: dict, user_id: int, data: dict[str, Any], ip_addr: str = "") -> dict[str, Any]:
    row = conn.execute("SELECT user_id, user_no, name, email, status FROM app_user WHERE user_id = %s", (user_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "用户不存在。")
    cur_roles = {r["role_code"] for r in conn.execute("SELECT role_code FROM user_role WHERE user_id = %s", (user_id,)).fetchall()}
    new_status = data.get("status", row["status"])
    if new_status not in ("ACTIVE", "DISABLED"):
        raise ApiError(400, "VALIDATION_FAILED", "无效状态。")
    new_roles = cur_roles
    if "roles" in data and data["roles"] is not None:
        new_roles = {str(r).strip().upper() for r in data["roles"] if str(r).strip().upper() in VALID_ROLES}
        if not new_roles:
            raise ApiError(400, "VALIDATION_FAILED", "至少保留一个有效角色。")

    # 禁止停用或降级最后一名有效管理员（User.Disable.LastAdmin）
    losing_admin = ("ADMIN" in cur_roles) and (new_status == "DISABLED" or "ADMIN" not in new_roles)
    if losing_admin:
        other_admins = int(
            conn.execute(
                """
                SELECT COUNT(*) AS c FROM app_user u
                  JOIN user_role ur ON ur.user_id = u.user_id
                 WHERE ur.role_code = 'ADMIN' AND u.status = 'ACTIVE' AND u.user_id <> %s
                """,
                (user_id,),
            ).fetchone()["c"]
        )
        if other_admins == 0:
            raise ApiError(409, "LAST_ADMIN", "系统至少需要保留一名启用状态的管理员，不能停用或取消管理员角色。")

    name = str(data.get("name") or row["name"]).strip()
    email = str(data.get("email") or row["email"]).strip().lower()
    conn.execute(
        "UPDATE app_user SET name = %s, email = %s, status = %s WHERE user_id = %s",
        (name, email, new_status, user_id),
    )
    if new_roles != cur_roles:
        conn.execute("DELETE FROM user_role WHERE user_id = %s", (user_id,))
        for rc in sorted(new_roles):
            conn.execute("INSERT INTO user_role (user_id, role_code) VALUES (%s, %s)", (user_id, rc))
    if new_status == "DISABLED":
        conn.execute("DELETE FROM user_session WHERE user_id = %s", (user_id,))

    pending_cnt = int(
        conn.execute(
            """
            SELECT COUNT(*) AS c FROM task_assignee ta
              JOIN task_case tc ON tc.tc_id = ta.tc_id
             WHERE ta.user_id = %s AND tc.stage <> 'COMPLETED'
            """,
            (user_id,),
        ).fetchone()["c"]
    )
    warning = f"提示：该用户当前仍有 {pending_cnt} 份未完成分配文书，请在任务管理中改派。" if (new_status == "DISABLED" and pending_cnt > 0) else ""
    write_audit(conn, actor["user_id"], actor["active_role"], "UPDATE_USER", "app_user", user_id, {"status": new_status, "roles": sorted(new_roles)}, ip_addr)
    return {"user_id": user_id, "name": name, "email": email, "status": new_status, "roles": sorted(new_roles), "warning": warning}


def reset_user_password(conn: Connection, actor: dict, user_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT user_id, name, email FROM app_user WHERE user_id = %s", (user_id,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "用户不存在。")
    temp_pwd = generate_temp_password(10)
    conn.execute(
        "UPDATE app_user SET pwd_hash = %s, must_change_pwd = true, failed_login_cnt = 0, locked_until = NULL WHERE user_id = %s",
        (hash_password(temp_pwd), user_id),
    )
    conn.execute("DELETE FROM user_session WHERE user_id = %s", (user_id,))
    enqueue_outbox(
        conn,
        "SEND_EMAIL",
        {
            "to": row["email"],
            "subject": "【法律论证标注系统】密码已被管理员重置",
            "body": f"{row['name']} 您好：\n\n管理员已为您重置密码，新的临时密码为：{temp_pwd}\n请登录后立即修改。",
        },
    )
    write_audit(conn, actor["user_id"], actor["active_role"], "ADMIN_RESET_PWD", "app_user", user_id, {})
    return {"user_id": user_id, "temp_password": temp_pwd}


def list_classes(conn: Connection, user: dict) -> list[dict]:
    if user["active_role"] == "ADMIN":
        cond, params = "1=1", ()
    elif user["active_role"] in ("TEACHER", "JUDGE"):
        cond, params = "(c.teacher_id = %s OR %s = 'ADMIN')", (user["user_id"], user["active_role"])
    else:
        cond, params = "EXISTS (SELECT 1 FROM class_member cm WHERE cm.class_id = c.class_id AND cm.user_id = %s)", (user["user_id"],)
    rows = conn.execute(
        f"""
        SELECT c.class_id, c.name, c.term, c.teacher_id, u.name AS teacher_name,
               c.invite_code, c.status, c.created_at,
               (SELECT COUNT(*) FROM class_member cm WHERE cm.class_id = c.class_id) AS member_cnt
          FROM class_room c
          JOIN app_user u ON u.user_id = c.teacher_id
         WHERE {cond}
         ORDER BY c.class_id DESC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_class_members(conn: Connection, class_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT u.user_id, u.user_no, u.name, u.email, u.status, cm.joined_at
          FROM class_member cm
          JOIN app_user u ON u.user_id = cm.user_id
         WHERE cm.class_id = %s
         ORDER BY u.user_no
        """,
        (class_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def create_class(conn: Connection, actor: dict, data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name") or "").strip()
    term = str(data.get("term") or "2026-2027-1").strip()
    if not name:
        raise ApiError(400, "VALIDATION_FAILED", "请输入教学班名称。")
    teacher_id = int(data.get("teacher_id") or actor["user_id"])
    code = generate_invite_code(8)
    row = conn.execute(
        """
        INSERT INTO class_room (name, term, teacher_id, invite_code, status)
        VALUES (%s, %s, %s, %s, 'ACTIVE') RETURNING *
        """,
        (name, term, teacher_id, code),
    ).fetchone()
    write_audit(conn, actor["user_id"], actor["active_role"], "CREATE_CLASS", "class_room", row["class_id"], {"name": name})
    return dict(row)


def add_class_member(conn: Connection, class_id: int, user_id: int) -> None:
    conn.execute(
        "INSERT INTO class_member (class_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (class_id, user_id),
    )


def remove_class_member(conn: Connection, class_id: int, user_id: int) -> None:
    conn.execute("DELETE FROM class_member WHERE class_id = %s AND user_id = %s", (class_id, user_id))


def join_class_by_code(conn: Connection, user: dict, invite_code: str) -> dict[str, Any]:
    code = (invite_code or "").strip().upper()
    row = conn.execute(
        "SELECT class_id, name, status FROM class_room WHERE upper(invite_code) = %s", (code,)
    ).fetchone()
    if row is None or row["status"] != "ACTIVE":
        raise ApiError(404, "INVALID_CODE", "邀请码无效或教学班已结课。")
    conn.execute(
        "INSERT INTO class_member (class_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (row["class_id"], user["user_id"]),
    )
    return {"class_id": row["class_id"], "name": row["name"]}
