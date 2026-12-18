"""幂等初始化预置管理员账号与系统默认配置（DR17、OP1）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg
from psycopg.rows import dict_row

from app.infra.security import hash_password

DEFAULT_CONFIGS = [
    ("prop_iou_threshold", "0.6", "命题对齐区间交并比阈值 η（0~1）"),
    ("mastery_window_size", "10", "个人掌握度滑动窗口样本处数"),
    ("mastery_min_samples", "3", "掌握度显示百分比的最小作答处数"),
    ("stats_min_class_samples", "5", "教学班学情排序的最小作答处数"),
    ("export_async_case_threshold", "20", "导出文书数超过该值时强制后台异步"),
]


def init_admin() -> None:
    url = os.environ["DATABASE_URL"]
    user_no = os.environ.get("ADMIN_USER_NO", "admin")
    name = os.environ.get("ADMIN_NAME", "系统管理员")
    email = os.environ.get("ADMIN_EMAIL", "admin@law.edu.cn")
    password = os.environ.get("ADMIN_PASSWORD", "Admin12345")
    seed_demo = os.environ.get("SEED_DEMO", "false").lower() in ("1", "true", "yes")

    with psycopg.connect(url, row_factory=dict_row, autocommit=False) as conn:
        for k, v, desc in DEFAULT_CONFIGS:
            conn.execute(
                """
                INSERT INTO system_config (config_key, config_value, description)
                VALUES (%s, %s, %s)
                ON CONFLICT (config_key) DO NOTHING
                """,
                (k, v, desc),
            )

        row = conn.execute("SELECT user_id FROM app_user WHERE user_no = %s", (user_no,)).fetchone()
        if row is None:
            # 生产模式（SEED_DEMO=false）强制首次登录改密（DR17）
            must_change = not seed_demo
            row = conn.execute(
                """
                INSERT INTO app_user (user_no, name, email, pwd_hash, status, must_change_pwd)
                VALUES (%s, %s, %s, %s, 'ACTIVE', %s)
                RETURNING user_id
                """,
                (user_no, name, email, hash_password(password), must_change),
            ).fetchone()
            uid = row["user_id"]
            conn.execute(
                "INSERT INTO user_role (user_id, role_code) VALUES (%s, 'ADMIN') ON CONFLICT DO NOTHING",
                (uid,),
            )
            conn.execute(
                """
                INSERT INTO audit_log (user_id, role_code, action, target_type, target_id, detail)
                VALUES (%s, 'ADMIN', 'INIT_ADMIN', 'app_user', %s, '{"note":"system bootstrap"}'::jsonb)
                """,
                (uid, str(uid)),
            )
            print(f"[init_admin] created admin account: {user_no} (must_change_pwd={must_change})")
        else:
            print(f"[init_admin] admin account '{user_no}' already exists.")
        conn.commit()


if __name__ == "__main__":
    init_admin()
