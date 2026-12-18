"""认证、会话、角色切换、改密与找回密码服务（Auth.* / QA.Security）。"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from psycopg import Connection

from app.config import settings
from app.infra.security import (
    generate_token,
    hash_password,
    sha256_hex,
    validate_password_policy,
    verify_password,
)
from app.service.common import enqueue_outbox, utcnow, write_audit
from app.service.errors import ApiError

ROLE_ORDER = ["ADMIN", "TEACHER", "JUDGE", "ANNOTATOR", "STUDENT"]
LOCK_THRESHOLD = 5
LOCK_MINUTES = 15


def _load_roles(conn: Connection, user_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT role_code FROM user_role WHERE user_id = %s", (user_id,)
    ).fetchall()
    rset = {r["role_code"] for r in rows}
    return [r for r in ROLE_ORDER if r in rset]


def _user_profile(conn: Connection, user_row: dict, active_role: str | None = None) -> dict[str, Any]:
    roles = _load_roles(conn, user_row["user_id"])
    chosen = active_role if active_role in roles else (roles[0] if roles else "STUDENT")
    return {
        "user_id": user_row["user_id"],
        "user_no": user_row["user_no"],
        "name": user_row["name"],
        "email": user_row["email"],
        "status": user_row["status"],
        "must_change_pwd": bool(user_row["must_change_pwd"]),
        "roles": roles,
        "active_role": chosen,
    }


def login(conn: Connection, account: str, password: str, ip_addr: str = "") -> dict[str, Any]:
    acc = (account or "").strip()
    if not acc or not password:
        raise ApiError(400, "VALIDATION_FAILED", "请输入学工号/邮箱和密码。")
    row = conn.execute(
        """
        SELECT user_id, user_no, name, email, pwd_hash, status, must_change_pwd,
               failed_login_cnt, locked_until
          FROM app_user
         WHERE lower(user_no) = lower(%s) OR lower(email) = lower(%s)
        """,
        (acc, acc),
    ).fetchone()
    if row is None:
        raise ApiError(401, "INVALID_CREDENTIALS", "账号或密码错误。")
    if row["status"] != "ACTIVE":
        raise ApiError(403, "ACCOUNT_DISABLED", "该账号已被停用，请联系管理员。")

    now = utcnow()
    if row["locked_until"] is not None and row["locked_until"] > now:
        mins = max(1, int((row["locked_until"] - now).total_seconds() // 60) + 1)
        raise ApiError(423, "ACCOUNT_LOCKED", f"连续输错密码次数过多，账号已锁定，请约 {mins} 分钟后再试。")

    if not verify_password(password, row["pwd_hash"]):
        cnt = int(row["failed_login_cnt"]) + 1
        locked = now + timedelta(minutes=LOCK_MINUTES) if cnt >= LOCK_THRESHOLD else None
        conn.execute(
            "UPDATE app_user SET failed_login_cnt = %s, locked_until = %s WHERE user_id = %s",
            (cnt, locked, row["user_id"]),
        )
        write_audit(conn, row["user_id"], "", "LOGIN_FAILED", "app_user", row["user_id"], {"cnt": cnt}, ip_addr)
        conn.commit()
        if locked:
            raise ApiError(423, "ACCOUNT_LOCKED", f"密码连续错误 {LOCK_THRESHOLD} 次，账号已锁定 {LOCK_MINUTES} 分钟。")
        left = LOCK_THRESHOLD - cnt
        raise ApiError(401, "INVALID_CREDENTIALS", f"账号或密码错误（再错 {left} 次将锁定 {LOCK_MINUTES} 分钟）。")

    roles = _load_roles(conn, row["user_id"])
    if not roles:
        raise ApiError(403, "NO_ROLE", "该账号尚未分配任何角色，请联系管理员。")
    active_role = roles[0]

    raw_sid = generate_token(32)
    sid_hash = sha256_hex(raw_sid)
    csrf_token = generate_token(24)
    expires = now + timedelta(minutes=settings.session_ttl_minutes)

    conn.execute(
        "UPDATE app_user SET failed_login_cnt = 0, locked_until = NULL WHERE user_id = %s",
        (row["user_id"],),
    )
    conn.execute(
        """
        INSERT INTO user_session (session_id, user_id, active_role, csrf_token, last_active_at, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (sid_hash, row["user_id"], active_role, csrf_token, now, expires),
    )
    write_audit(conn, row["user_id"], active_role, "LOGIN", "app_user", row["user_id"], {}, ip_addr)
    return {
        "session_token": raw_sid,
        "csrf_token": csrf_token,
        "user": _user_profile(conn, row, active_role),
    }


def demo_login(conn: Connection, user_no: str, preferred_role: str | None = None, ip_addr: str = "") -> dict[str, Any]:
    """受 SHOW_DEMO_HINT 开关保护的一键演示登录（便于课程答辩与在线 Demo 快速切换角色）。"""
    allowed = {"admin", "T001", "T002", "T003", "2026001", "2026002"}
    uno = (user_no or "").strip()
    if uno not in allowed:
        raise ApiError(403, "FORBIDDEN", "该账号不在演示快捷名单中。")
    row = conn.execute(
        "SELECT user_id, user_no, name, email, status, must_change_pwd FROM app_user WHERE user_no = %s",
        (uno,),
    ).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "演示账号不存在（请确认已开启 SEED_DEMO=true）。")
    if row["status"] != "ACTIVE":
        conn.execute("UPDATE app_user SET status = 'ACTIVE' WHERE user_id = %s", (row["user_id"],))
        row = dict(row); row["status"] = "ACTIVE"
    roles = _load_roles(conn, row["user_id"])
    active_role = preferred_role if preferred_role in roles else (roles[0] if roles else "STUDENT")
    now = utcnow()
    raw_sid = generate_token(32)
    sid_hash = sha256_hex(raw_sid)
    csrf_token = generate_token(24)
    expires = now + timedelta(minutes=settings.session_ttl_minutes)
    conn.execute(
        "INSERT INTO user_session (session_id, user_id, active_role, csrf_token, last_active_at, expires_at) VALUES (%s,%s,%s,%s,%s,%s)",
        (sid_hash, row["user_id"], active_role, csrf_token, now, expires),
    )
    write_audit(conn, row["user_id"], active_role, "DEMO_LOGIN", "app_user", row["user_id"], {}, ip_addr)
    return {"session_token": raw_sid, "csrf_token": csrf_token, "user": _user_profile(conn, row, active_role)}


def get_session_user(conn: Connection, raw_sid: str) -> dict[str, Any] | None:
    if not raw_sid:
        return None
    sid_hash = sha256_hex(raw_sid)
    row = conn.execute(
        """
        SELECT s.session_id, s.user_id, s.active_role, s.csrf_token, s.last_active_at, s.expires_at,
               u.user_no, u.name, u.email, u.status, u.must_change_pwd
          FROM user_session s
          JOIN app_user u ON u.user_id = s.user_id
         WHERE s.session_id = %s
        """,
        (sid_hash,),
    ).fetchone()
    if row is None:
        return None
    now = utcnow()
    if row["status"] != "ACTIVE" or row["expires_at"] <= now:
        conn.execute("DELETE FROM user_session WHERE session_id = %s", (sid_hash,))
        return None
    # 滑动续期（减少写放大：超过 60 秒再更新）
    if (now - row["last_active_at"]).total_seconds() >= 60:
        new_exp = now + timedelta(minutes=settings.session_ttl_minutes)
        conn.execute(
            "UPDATE user_session SET last_active_at = %s, expires_at = %s WHERE session_id = %s",
            (now, new_exp, sid_hash),
        )
    profile = _user_profile(conn, row, row["active_role"])
    profile["csrf_token"] = row["csrf_token"]
    profile["session_hash"] = sid_hash
    return profile


def logout(conn: Connection, raw_sid: str) -> None:
    if raw_sid:
        conn.execute("DELETE FROM user_session WHERE session_id = %s", (sha256_hex(raw_sid),))


def switch_role(conn: Connection, user: dict, target_role: str) -> dict[str, Any]:
    if target_role not in user["roles"]:
        raise ApiError(403, "FORBIDDEN", f"您未拥有 {target_role} 角色，无法切换。")
    conn.execute(
        "UPDATE user_session SET active_role = %s WHERE session_id = %s",
        (target_role, user["session_hash"]),
    )
    updated = dict(user)
    updated["active_role"] = target_role
    return updated


def change_password(
    conn: Connection, user: dict, old_password: str, new_password: str, ip_addr: str = ""
) -> None:
    row = conn.execute(
        "SELECT pwd_hash FROM app_user WHERE user_id = %s", (user["user_id"],)
    ).fetchone()
    if row is None or not verify_password(old_password or "", row["pwd_hash"]):
        raise ApiError(400, "INVALID_PASSWORD", "当前密码不正确。")
    err = validate_password_policy(new_password or "")
    if err:
        raise ApiError(400, "WEAK_PASSWORD", err)
    if old_password == new_password:
        raise ApiError(400, "SAME_PASSWORD", "新密码不能与旧密码相同。")
    conn.execute(
        "UPDATE app_user SET pwd_hash = %s, must_change_pwd = false WHERE user_id = %s",
        (hash_password(new_password), user["user_id"]),
    )
    # 踢出该用户其他旧会话
    conn.execute(
        "DELETE FROM user_session WHERE user_id = %s AND session_id <> %s",
        (user["user_id"], user["session_hash"]),
    )
    write_audit(conn, user["user_id"], user["active_role"], "CHANGE_PASSWORD", "app_user", user["user_id"], {}, ip_addr)


def request_password_reset(conn: Connection, email: str, base_url: str = "") -> None:
    em = (email or "").strip().lower()
    if not em:
        raise ApiError(400, "VALIDATION_FAILED", "请输入注册邮箱。")
    row = conn.execute(
        "SELECT user_id, name, email, status FROM app_user WHERE lower(email) = %s", (em,)
    ).fetchone()
    if row is None or row["status"] != "ACTIVE":
        # 不暴露邮箱是否存在
        return
    raw_token = generate_token(24)
    exp = utcnow() + timedelta(hours=1)
    conn.execute(
        "INSERT INTO password_reset_token (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
        (sha256_hex(raw_token), row["user_id"], exp),
    )
    reset_link = f"{base_url.rstrip('/')}/#reset-password?token={raw_token}" if base_url else raw_token
    enqueue_outbox(
        conn,
        "SEND_EMAIL",
        {
            "to": row["email"],
            "subject": "【法律论证标注系统】密码重置验证",
            "body": f"{row['name']} 您好：\n\n您发起了密码重置请求，请使用以下重置令牌（1 小时内有效）：\n{raw_token}\n\n或访问：{reset_link}\n\n如非本人操作请忽略本邮件。",
        },
    )


def confirm_password_reset(conn: Connection, token: str, new_password: str) -> None:
    err = validate_password_policy(new_password or "")
    if err:
        raise ApiError(400, "WEAK_PASSWORD", err)
    th = sha256_hex((token or "").strip())
    row = conn.execute(
        "SELECT token_hash, user_id, expires_at, used_at FROM password_reset_token WHERE token_hash = %s",
        (th,),
    ).fetchone()
    if row is None or row["used_at"] is not None or row["expires_at"] <= utcnow():
        raise ApiError(400, "INVALID_TOKEN", "重置令牌无效或已过期，请重新申请。")
    conn.execute(
        "UPDATE app_user SET pwd_hash = %s, must_change_pwd = false, failed_login_cnt = 0, locked_until = NULL WHERE user_id = %s",
        (hash_password(new_password), row["user_id"]),
    )
    conn.execute("UPDATE password_reset_token SET used_at = now() WHERE token_hash = %s", (th,))
    conn.execute("DELETE FROM user_session WHERE user_id = %s", (row["user_id"],))
