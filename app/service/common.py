"""应用服务公共辅助：审计、发件箱、通知、指南加载、序号重排、文件记录与掌握度重算。"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.domain.mastery import compute_mastery
from app.domain.model import LabelDef, RelRecord, RelTypeDef, SpanItem
from app.domain.notation import format_notations
from app.infra.storage import StoredFile, save_bytes

_PROP_TABLES = {
    "annotation_prop_item": "ap_id",
    "final_prop": "tc_id",
    "std_prop": "std_id",
    "attempt_prop": "attempt_id",
}

_REL_TABLES = {
    "annotation_rel_item": ("annotation_rel_arg", "ar_id", "final_prop_id"),
    "final_rel": ("final_rel_arg", "tc_id", "final_prop_id"),
    "std_rel": ("std_rel_arg", "std_id", "std_prop_id"),
    "attempt_rel": ("attempt_rel_arg", "attempt_id", "std_prop_id"),
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_config(conn: Connection, key: str, default: str = "") -> str:
    row = conn.execute(
        "SELECT config_value FROM system_config WHERE config_key = %s", (key,)
    ).fetchone()
    return row["config_value"] if row else default


def get_config_float(conn: Connection, key: str, default: float) -> float:
    try:
        return float(get_config(conn, key, str(default)))
    except ValueError:
        return default


def get_config_int(conn: Connection, key: str, default: int) -> int:
    try:
        return int(float(get_config(conn, key, str(default))))
    except ValueError:
        return default


def write_audit(
    conn: Connection,
    user_id: int | None,
    role_code: str,
    action: str,
    target_type: str = "",
    target_id: Any = "",
    detail: dict[str, Any] | None = None,
    ip_addr: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO audit_log (user_id, role_code, action, target_type, target_id, detail, ip_addr)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            user_id,
            role_code or "",
            action,
            target_type,
            str(target_id) if target_id is not None else "",
            Jsonb(detail or {}),
            (ip_addr or "")[:64],
        ),
    )


def create_notification(
    conn: Connection,
    user_id: int,
    event_type: str,
    title: str,
    content: str = "",
    link: str = "#dashboard",
) -> int:
    row = conn.execute(
        """
        INSERT INTO notification (user_id, event_type, title, content, link)
        VALUES (%s, %s, %s, %s, %s) RETURNING n_id
        """,
        (user_id, event_type, title[:160], content, link[:200]),
    ).fetchone()
    return int(row["n_id"])


def enqueue_outbox(
    conn: Connection,
    event_type: str,
    payload: dict[str, Any],
    dedup_key: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO outbox_event (event_type, dedup_key, payload, status)
        VALUES (%s, %s, %s, 'PENDING')
        ON CONFLICT (dedup_key) WHERE dedup_key IS NOT NULL DO NOTHING
        """,
        (event_type, dedup_key, Jsonb(payload)),
    )


def save_file_record(
    conn: Connection,
    owner_type: str,
    owner_id: int | None,
    subdir: str,
    orig_name: str,
    data: bytes,
    mime_type: str = "application/octet-stream",
) -> tuple[int, StoredFile]:
    sf = save_bytes(subdir, orig_name, data, mime_type)
    row = conn.execute(
        """
        INSERT INTO file_store (owner_type, owner_id, orig_name, rel_path, mime_type, size_bytes, sha256)
        VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING file_id
        """,
        (owner_type, owner_id, sf.orig_name, sf.rel_path, sf.mime_type, sf.size_bytes, sf.sha256),
    ).fetchone()
    return int(row["file_id"]), sf


def record_client_op(
    conn: Connection, scope_type: str, owner_id: int, client_op_id: str | None
) -> bool:
    """记录客户端写操作幂等键；返回 True 表示新操作，False 表示重复操作。"""
    if not client_op_id:
        return True
    cur = conn.execute(
        """
        INSERT INTO client_op_log (scope_type, owner_id, client_op_id)
        VALUES (%s, %s, %s)
        ON CONFLICT DO NOTHING
        """,
        (scope_type, owner_id, client_op_id[:64]),
    )
    return cur.rowcount == 1


def load_guide_defs(
    conn: Connection, version_id: int
) -> tuple[dict[int, LabelDef], dict[str, RelTypeDef], list[dict], list[dict]]:
    lrows = conn.execute(
        """
        SELECT label_id, version_id, category, code, name, level, parent_id,
               definition, markers, pos_examples, neg_examples, confused_codes, hint, order_no
          FROM label
         WHERE version_id = %s
         ORDER BY order_no, label_id
        """,
        (version_id,),
    ).fetchall()
    parent_ids = {r["parent_id"] for r in lrows if r["parent_id"] is not None}
    by_id_raw = {r["label_id"]: r for r in lrows}

    def root_info(r: dict) -> tuple[str, str]:
        if r["category"] == "NON_ARG":
            return "NA", "非论证成分"
        cur = r
        guard = 0
        while cur["parent_id"] is not None and cur["parent_id"] in by_id_raw and guard < 10:
            cur = by_id_raw[cur["parent_id"]]
            guard += 1
        return cur["code"], cur["name"]

    labels_by_id: dict[int, LabelDef] = {}
    labels_dict: list[dict] = []
    for r in lrows:
        rc, rn = root_info(r)
        is_leaf = r["label_id"] not in parent_ids
        labels_by_id[r["label_id"]] = LabelDef(
            label_id=r["label_id"],
            category=r["category"],
            code=r["code"],
            name=r["name"],
            level=r["level"],
            parent_id=r["parent_id"],
            is_leaf=is_leaf,
            root_code=rc,
        )
        item = dict(r)
        item["is_leaf"] = is_leaf
        item["root_code"] = rc
        item["root_name"] = rn
        item["parent_code"] = by_id_raw[r["parent_id"]]["code"] if r["parent_id"] in by_id_raw else ""
        labels_dict.append(item)

    rrows = conn.execute(
        """
        SELECT rt_id, version_id, code, name, min_premises, max_premises,
               require_mixed_level, can_target_rel, is_directed, glyph_type,
               definition, markers, pos_examples, neg_examples, order_no
          FROM guide_relation_type
         WHERE version_id = %s
         ORDER BY order_no, rt_id
        """,
        (version_id,),
    ).fetchall()
    rels_by_code = {
        r["code"]: RelTypeDef(
            code=r["code"],
            name=r["name"],
            min_premises=r["min_premises"],
            max_premises=r["max_premises"],
            require_mixed_level=r["require_mixed_level"],
            can_target_rel=r["can_target_rel"],
            is_directed=r["is_directed"],
            glyph_type=r["glyph_type"],
        )
        for r in rrows
    }
    return labels_by_id, rels_by_code, labels_dict, [dict(r) for r in rrows]


def renumber_props(conn: Connection, table: str, fk_val: int) -> None:
    fk_col = _PROP_TABLES[table]
    conn.execute(
        f"UPDATE {table} SET seq_no = NULL WHERE {fk_col} = %s AND item_kind = 'PROP'",
        (fk_val,),
    )
    rows = conn.execute(
        f"""
        SELECT item_id FROM {table}
         WHERE {fk_col} = %s AND item_kind = 'PROP'
         ORDER BY char_start, item_id
        """,
        (fk_val,),
    ).fetchall()
    for idx, r in enumerate(rows, start=1):
        conn.execute(
            f"UPDATE {table} SET seq_no = %s WHERE item_id = %s", (idx, r["item_id"])
        )


def load_prop_items(
    conn: Connection, table: str, fk_val: int, labels_dict: list[dict]
) -> list[dict]:
    fk_col = _PROP_TABLES[table]
    lmap = {x["label_id"]: x for x in labels_dict}
    extra_cols = ""
    if table in ("annotation_prop_item", "attempt_prop"):
        extra_cols = ", state"
    elif table == "std_prop":
        extra_cols = ", explain"
    elif table == "final_prop":
        extra_cols = ", source_type, source_user_ids, reason, decided_by, decided_at"
    rows = conn.execute(
        f"""
        SELECT item_id, item_kind, seq_no, char_start, char_end, quote, label_id{extra_cols}
          FROM {table}
         WHERE {fk_col} = %s
         ORDER BY char_start, item_id
        """,
        (fk_val,),
    ).fetchall()
    out: list[dict] = []
    for r in rows:
        d = dict(r)
        lb = lmap.get(d["label_id"]) if d["label_id"] is not None else None
        d["label_code"] = lb["code"] if lb else ""
        d["label_name"] = lb["name"] if lb else ""
        d["root_code"] = lb["root_code"] if lb else ("NA" if d["item_kind"] == "NON_ARG" else "")
        d["root_name"] = lb["root_name"] if lb else ""
        d.setdefault("state", "LABELED")
        d.setdefault("explain", "")
        out.append(d)
    return out


def to_span_items(items: list[dict]) -> list[SpanItem]:
    return [
        SpanItem(
            item_id=int(x["item_id"]),
            item_kind=x["item_kind"],
            char_start=int(x["char_start"]),
            char_end=int(x["char_end"]),
            label_id=x["label_id"],
            label_code=x.get("label_code", ""),
            label_name=x.get("label_name", ""),
            root_code=x.get("root_code", ""),
            seq_no=x.get("seq_no"),
            state=x.get("state", "LABELED"),
            quote=x.get("quote", ""),
            explain=x.get("explain", ""),
        )
        for x in items
    ]


def load_rel_items(
    conn: Connection, rel_table: str, fk_val: int, prop_id_to_seq: dict[int, int] | None = None
) -> list[dict]:
    arg_table, fk_col, arg_prop_col = _REL_TABLES[rel_table]
    extra_cols = ""
    if rel_table == "std_rel":
        extra_cols = ", explain"
    elif rel_table == "final_rel":
        extra_cols = ", source_type, source_user_ids, reason, decided_by, decided_at"
    rows = conn.execute(
        f"""
        SELECT rel_id, rel_code, target_type, target_prop_id, target_rel_id{extra_cols}
          FROM {rel_table}
         WHERE {fk_col} = %s
         ORDER BY rel_id
        """,
        (fk_val,),
    ).fetchall()
    if not rows:
        return []
    rids = [r["rel_id"] for r in rows]
    arows = conn.execute(
        f"SELECT rel_id, {arg_prop_col} AS prop_id FROM {arg_table} WHERE rel_id = ANY(%s) ORDER BY {arg_prop_col}",
        (rids,),
    ).fetchall()
    args_map: dict[int, list[int]] = {}
    for a in arows:
        args_map.setdefault(a["rel_id"], []).append(int(a["prop_id"]))
    out: list[dict] = []
    recs: list[RelRecord] = []
    for r in rows:
        d = dict(r)
        prems = args_map.get(r["rel_id"], [])
        if prop_id_to_seq:
            prems = sorted(prems, key=lambda pid: prop_id_to_seq.get(pid, pid))
        d["premise_prop_ids"] = prems
        d.setdefault("explain", "")
        out.append(d)
        recs.append(
            RelRecord(
                rel_id=int(r["rel_id"]),
                rel_code=r["rel_code"],
                premise_prop_ids=tuple(prems),
                target_type=r["target_type"],
                target_prop_id=r["target_prop_id"],
                target_rel_id=r["target_rel_id"],
                explain=d["explain"],
            )
        )
    if prop_id_to_seq is not None:
        nots = format_notations(recs, prop_id_to_seq)
        for d in out:
            d["notation"] = nots.get(d["rel_id"], "")
    return out


def to_rel_records(items: list[dict]) -> list[RelRecord]:
    return [
        RelRecord(
            rel_id=int(x["rel_id"]),
            rel_code=x["rel_code"],
            premise_prop_ids=tuple(int(p) for p in x.get("premise_prop_ids", [])),
            target_type=x["target_type"],
            target_prop_id=x.get("target_prop_id"),
            target_rel_id=x.get("target_rel_id"),
            explain=x.get("explain", ""),
        )
        for x in items
    ]


def ensure_default_kps(conn: Connection, labels: list[dict], rel_types: list[dict]) -> None:
    """为指南中尚未绑定知识点的标签与关系自动补齐默认知识点（KP.Init）。"""
    kp_by_code = {
        r["default_label_code"]: r["kp_id"]
        for r in conn.execute(
            "SELECT kp_id, default_label_code FROM knowledge_point WHERE default_label_code IS NOT NULL"
        ).fetchall()
    }
    pending_parents: list[tuple[int, str]] = []
    for idx, lb in enumerate(labels, start=1):
        code = lb["code"]
        if code in kp_by_code:
            continue
        kp_code = f"KP-{code}"[:32]
        exists = conn.execute("SELECT kp_id FROM knowledge_point WHERE kp_code = %s", (kp_code,)).fetchone()
        if exists:
            conn.execute(
                "UPDATE knowledge_point SET default_label_code = %s WHERE kp_id = %s AND default_label_code IS NULL",
                (code, exists["kp_id"]),
            )
            kp_by_code[code] = exists["kp_id"]
            continue
        pcode = lb.get("parent_code") or ""
        pid = kp_by_code.get(pcode) if pcode else None
        row = conn.execute(
            """
            INSERT INTO knowledge_point (kp_code, name, description, module, parent_id, default_label_code, order_no)
            VALUES (%s, %s, %s, 'PROP', %s, %s, %s) RETURNING kp_id
            """,
            (kp_code, lb["name"][:100], lb.get("definition", ""), pid, code, idx),
        ).fetchone()
        kp_by_code[code] = row["kp_id"]
        if pcode and pid is None:
            pending_parents.append((row["kp_id"], pcode))
    for kid, pcode in pending_parents:
        if pcode in kp_by_code:
            conn.execute("UPDATE knowledge_point SET parent_id = %s WHERE kp_id = %s", (kp_by_code[pcode], kid))

    for idx, rt in enumerate(rel_types, start=50):
        code = rt["code"]
        exists = conn.execute(
            "SELECT kp_id FROM knowledge_point WHERE default_rel_code = %s", (code,)
        ).fetchone()
        if exists:
            continue
        kp_code = f"KP-REL-{code}"[:32]
        ex2 = conn.execute("SELECT kp_id FROM knowledge_point WHERE kp_code = %s", (kp_code,)).fetchone()
        if ex2:
            conn.execute(
                "UPDATE knowledge_point SET default_rel_code = %s WHERE kp_id = %s AND default_rel_code IS NULL",
                (code, ex2["kp_id"]),
            )
            continue
        conn.execute(
            """
            INSERT INTO knowledge_point (kp_code, name, description, module, default_rel_code, order_no)
            VALUES (%s, %s, %s, 'REL', %s, %s)
            """,
            (kp_code, rt["name"][:100], rt.get("definition", ""), code, idx),
        )


def load_kp_resolver(conn: Connection) -> tuple[dict[str, int], dict[str, int], dict[str, int], int]:
    rules = {
        r["error_key"]: int(r["kp_id"])
        for r in conn.execute("SELECT error_key, kp_id FROM kp_error_rule").fetchall()
    }
    by_lbl = {
        r["default_label_code"]: int(r["kp_id"])
        for r in conn.execute(
            "SELECT default_label_code, kp_id FROM knowledge_point WHERE default_label_code IS NOT NULL"
        ).fetchall()
    }
    by_rel = {
        r["default_rel_code"]: int(r["kp_id"])
        for r in conn.execute(
            "SELECT default_rel_code, kp_id FROM knowledge_point WHERE default_rel_code IS NOT NULL"
        ).fetchall()
    }
    fb = conn.execute("SELECT kp_id FROM knowledge_point ORDER BY kp_id LIMIT 1").fetchone()
    if fb is None:
        fb = conn.execute(
            "INSERT INTO knowledge_point (kp_code, name, description, module, order_no) VALUES ('KP-GENERAL','综合论证知识点','系统兜底知识点','CUSTOM',999) RETURNING kp_id"
        ).fetchone()
    return rules, by_lbl, by_rel, int(fb["kp_id"])


def resolve_diff_kp(
    rules: dict[str, int],
    by_lbl: dict[str, int],
    by_rel: dict[str, int],
    fallback_kp_id: int,
    subject: str,
    diff_type: str,
    std_code: str,
    my_code: str,
) -> int:
    candidates = [
        f"{subject}:{diff_type}:{std_code}:{my_code}",
        f"{subject}:{diff_type}:{my_code}",
        f"{subject}:{diff_type}:{std_code}",
        f"{subject}:{diff_type}",
    ]
    for k in candidates:
        if k in rules:
            return rules[k]
    if subject == "PROP":
        if std_code and std_code in by_lbl:
            return by_lbl[std_code]
        if my_code and my_code in by_lbl:
            return by_lbl[my_code]
    else:
        if std_code and std_code in by_rel:
            return by_rel[std_code]
        if my_code and my_code in by_rel:
            return by_rel[my_code]
    return fallback_kp_id


def bump_daily_stats(
    conn: Connection,
    stat_date: date,
    user_id: int,
    kp_id: int,
    source_type: str,
    diff_type: str,
    is_match: bool,
) -> None:
    init_counts = {} if is_match else {diff_type: 1}
    conn.execute(
        """
        INSERT INTO stats_daily_summary (stat_date, user_id, kp_id, source_type, total_cnt, correct_cnt, diff_counts)
        VALUES (%s, %s, %s, %s, 1, %s, %s)
        ON CONFLICT (stat_date, user_id, kp_id, source_type)
        DO UPDATE SET
            total_cnt = stats_daily_summary.total_cnt + 1,
            correct_cnt = stats_daily_summary.correct_cnt + EXCLUDED.correct_cnt,
            diff_counts = CASE
                WHEN %s THEN stats_daily_summary.diff_counts
                ELSE jsonb_set(
                    stats_daily_summary.diff_counts,
                    ARRAY[%s],
                    to_jsonb(COALESCE((stats_daily_summary.diff_counts->>%s)::int, 0) + 1),
                    true
                )
            END,
            updated_at = now()
        """,
        (
            stat_date,
            user_id,
            kp_id,
            source_type,
            1 if is_match else 0,
            Jsonb(init_counts),
            is_match,
            diff_type,
            diff_type,
        ),
    )


def recalc_mastery(conn: Connection, student_id: int, kp_id: int) -> None:
    win = get_config_int(conn, "mastery_window_size", 10)
    min_s = get_config_int(conn, "mastery_min_samples", 3)
    recs = conn.execute(
        """
        SELECT d.is_match, e.evaluated_at
          FROM diff_item d
          JOIN evaluation e ON e.eval_id = d.eval_id
         WHERE e.user_id = %s AND d.kp_id = %s AND e.source_type = 'PRACTICE'
         ORDER BY e.evaluated_at DESC, d.item_no DESC
        """,
        (student_id, kp_id),
    ).fetchall()
    if not recs:
        return
    mr = compute_mastery([bool(r["is_match"]) for r in recs], len(recs), win, min_s)
    last_err = next((r["evaluated_at"] for r in recs if not r["is_match"]), None)
    conn.execute(
        """
        INSERT INTO mastery_record (
            student_id, kp_id, window_cnt, window_correct_cnt, total_cnt, master_rate, level, last_error_at, updated_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
        ON CONFLICT (student_id, kp_id) DO UPDATE SET
            window_cnt = EXCLUDED.window_cnt,
            window_correct_cnt = EXCLUDED.window_correct_cnt,
            total_cnt = EXCLUDED.total_cnt,
            master_rate = EXCLUDED.master_rate,
            level = EXCLUDED.level,
            last_error_at = EXCLUDED.last_error_at,
            updated_at = now()
        """,
        (student_id, kp_id, mr.window_cnt, mr.window_correct_cnt, mr.total_cnt, mr.master_rate, mr.level, last_err),
    )
