"""教学支持服务：指南阅读、知识点管理、标准样例、两阶段练习、自动比对、个人掌握度与正式自查（UC14–UC18）。"""
from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app.domain.comparer import compare_propositions, compare_relations
from app.domain.layout import compute_auto_layout
from app.domain.stage_machine import StageMachine
from app.service.annotation_service import apply_prop_ops, apply_rel_ops
from app.service.common import (
    bump_daily_stats,
    enqueue_outbox,
    get_config_float,
    load_guide_defs,
    load_kp_resolver,
    load_prop_items,
    load_rel_items,
    recalc_mastery,
    record_client_op,
    renumber_props,
    resolve_diff_kp,
    to_rel_records,
    to_span_items,
    utcnow,
    write_audit,
)
from app.service.errors import ApiError


def mark_label_read(conn: Connection, user: dict, version_id: int, label_id: int) -> None:
    conn.execute(
        """
        INSERT INTO label_read_progress (user_id, version_id, label_id)
        VALUES (%s, %s, %s) ON CONFLICT DO NOTHING
        """,
        (user["user_id"], version_id, label_id),
    )


# ---------- 知识点与错误归因规则 ----------
def list_kps(conn: Connection) -> dict[str, Any]:
    kps = [
        dict(r)
        for r in conn.execute("SELECT * FROM knowledge_point ORDER BY module, order_no, kp_id").fetchall()
    ]
    rules = [
        dict(r)
        for r in conn.execute(
            """
            SELECT r.*, k.kp_code, k.name AS kp_name
              FROM kp_error_rule r
              JOIN knowledge_point k ON k.kp_id = r.kp_id
             ORDER BY r.error_key
            """
        ).fetchall()
    ]
    return {"items": kps, "rules": rules}


def create_kp(conn: Connection, actor: dict, data: dict[str, Any]) -> dict[str, Any]:
    code = str(data.get("kp_code") or "").strip().upper()
    name = str(data.get("name") or "").strip()
    mod = str(data.get("module") or "CUSTOM").upper()
    if not code or not name or mod not in ("PROP", "REL", "CUSTOM"):
        raise ApiError(400, "VALIDATION_FAILED", "知识点代码、名称、模块为必填。")
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO knowledge_point (kp_code, name, description, module, parent_id, order_no)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
                """,
                (code[:32], name[:100], str(data.get("description") or ""), mod, data.get("parent_id") or None, int(data.get("order_no") or 100)),
            ).fetchone()
    except UniqueViolation:
        raise ApiError(409, "DUPLICATE", f"知识点代码 {code} 已存在。")
    write_audit(conn, actor["user_id"], actor["active_role"], "CREATE_KP", "knowledge_point", row["kp_id"], {"kp_code": code})
    return dict(row)


def update_kp(conn: Connection, actor: dict, kp_id: int, data: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM knowledge_point WHERE kp_id = %s", (kp_id,)).fetchone()
    if not row:
        raise ApiError(404, "NOT_FOUND", "知识点不存在。")
    name = str(data.get("name") or row["name"]).strip()[:100]
    desc = str(data.get("description") if data.get("description") is not None else row["description"])
    status = data.get("status", row["status"])
    if status not in ("ACTIVE", "DISABLED"):
        raise ApiError(400, "VALIDATION_FAILED", "无效状态。")
    conn.execute("UPDATE knowledge_point SET name = %s, description = %s, status = %s WHERE kp_id = %s", (name, desc, status, kp_id))
    return dict(conn.execute("SELECT * FROM knowledge_point WHERE kp_id = %s", (kp_id,)).fetchone())


def upsert_kp_rule(conn: Connection, actor: dict, data: dict[str, Any]) -> dict[str, Any]:
    ek = str(data.get("error_key") or "").strip()
    kp_id = int(data.get("kp_id") or 0)
    desc = str(data.get("description") or "").strip()
    if not ek or not kp_id:
        raise ApiError(400, "VALIDATION_FAILED", "error_key 与 kp_id 为必填。")
    row = conn.execute(
        """
        INSERT INTO kp_error_rule (error_key, kp_id, description, updated_at)
        VALUES (%s,%s,%s,now())
        ON CONFLICT (error_key) DO UPDATE SET kp_id = EXCLUDED.kp_id, description = EXCLUDED.description, updated_at = now()
        RETURNING *
        """,
        (ek[:120], kp_id, desc[:200]),
    ).fetchone()
    return dict(row)


def delete_kp_rule(conn: Connection, error_key: str) -> None:
    conn.execute("DELETE FROM kp_error_rule WHERE error_key = %s", (error_key,))


# ---------- 标准样例 ----------
def list_samples(conn: Connection, user: dict) -> list[dict]:
    cond = "s.status = 'PUBLISHED'" if user["active_role"] in ("STUDENT", "ANNOTATOR") else "1=1"
    rows = conn.execute(
        f"""
        SELECT s.*, c.case_no, c.title, c.case_type, c.char_count, g.version_no, u.name AS author_name,
               (SELECT COUNT(*) FROM std_prop p WHERE p.std_id = s.std_id AND p.item_kind = 'PROP') AS prop_cnt,
               (SELECT COUNT(*) FROM std_rel r WHERE r.std_id = s.std_id) AS rel_cnt
          FROM std_annotation s
          JOIN case_doc c ON c.case_id = s.case_id
          JOIN guide_version g ON g.version_id = s.version_id
          LEFT JOIN app_user u ON u.user_id = s.author_id
         WHERE {cond}
         ORDER BY s.std_id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_sample(conn: Connection, std_id: int) -> dict[str, Any]:
    s = conn.execute(
        """
        SELECT s.*, c.case_no, c.title, c.case_type, c.court, c.reasoning_text, c.full_text,
               g.version_no, u.name AS author_name
          FROM std_annotation s
          JOIN case_doc c ON c.case_id = s.case_id
          JOIN guide_version g ON g.version_id = s.version_id
          LEFT JOIN app_user u ON u.user_id = s.author_id
         WHERE s.std_id = %s
        """,
        (std_id,),
    ).fetchone()
    if not s:
        raise ApiError(404, "NOT_FOUND", "标准样例不存在。")
    _, _, labels_dict, rel_types_dict = load_guide_defs(conn, s["version_id"])
    items = load_prop_items(conn, "std_prop", std_id, labels_dict)
    props_only = [p for p in items if p["item_kind"] == "PROP"]
    seq_map = {p["item_id"]: p["seq_no"] for p in props_only}
    rels = load_rel_items(conn, "std_rel", std_id, seq_map)
    positions = compute_auto_layout([p["item_id"] for p in props_only], to_rel_records(rels), seq_map) if props_only else {}
    return {
        "sample": dict(s),
        "items": items,
        "props": props_only,
        "rels": rels,
        "labels": labels_dict,
        "rel_types": rel_types_dict,
        "positions": positions,
    }


def create_sample(conn: Connection, actor: dict, data: dict[str, Any]) -> dict[str, Any]:
    case_id = int(data.get("case_id") or 0)
    version_id = int(data.get("version_id") or 0)
    diff = str(data.get("difficulty") or "MEDIUM").upper()
    if diff not in ("EASY", "MEDIUM", "HARD"):
        diff = "MEDIUM"
    note = str(data.get("note") or "").strip()
    from_tc_id = data.get("from_tc_id")

    if from_tc_id:
        tc = conn.execute(
            "SELECT tc.tc_id, tc.case_id, tc.stage, t.guide_version_id FROM task_case tc JOIN task t ON t.task_id = tc.task_id WHERE tc.tc_id = %s",
            (int(from_tc_id),),
        ).fetchone()
        if not tc:
            raise ApiError(404, "NOT_FOUND", "源任务文书不存在。")
        if tc["stage"] in ("PROP_ANNOTATING", "WAIT_PROP_JUDGE"):
            raise ApiError(409, "NOT_FINALIZED", "源文书命题尚未定稿，无法复制为标准样例。")
        case_id = int(tc["case_id"])
        version_id = int(tc["guide_version_id"])

    if not case_id or not version_id:
        raise ApiError(400, "VALIDATION_FAILED", "请选择文书和指南版本。")
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO std_annotation (case_id, version_id, author_id, status, difficulty, note)
                VALUES (%s,%s,%s,'DRAFT',%s,%s) RETURNING std_id
                """,
                (case_id, version_id, actor["user_id"], diff, note),
            ).fetchone()
    except UniqueViolation:
        raise ApiError(409, "DUPLICATE_SAMPLE", "该文书在所选指南版本下已存在标准样例（BR16）。")
    std_id = int(row["std_id"])

    if from_tc_id:
        fps = conn.execute("SELECT * FROM final_prop WHERE tc_id = %s ORDER BY char_start", (int(from_tc_id),)).fetchall()
        fp_to_sp: dict[int, int] = {}
        for fp in fps:
            sp = conn.execute(
                """
                INSERT INTO std_prop (std_id, item_kind, seq_no, char_start, char_end, quote, label_id, explain)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING item_id
                """,
                (std_id, fp["item_kind"], fp["seq_no"], fp["char_start"], fp["char_end"], fp["quote"], fp["label_id"], fp["reason"] or ""),
            ).fetchone()
            fp_to_sp[fp["item_id"]] = int(sp["item_id"])
        frs = load_rel_items(conn, "final_rel", int(from_tc_id))
        fr_to_sr: dict[int, int] = {}
        rem = list(frs)
        while rem:
            prog = False
            for r in list(rem):
                trid = None
                if r["target_type"] == "REL":
                    if r["target_rel_id"] not in fr_to_sr:
                        continue
                    trid = fr_to_sr[r["target_rel_id"]]
                tpid = fp_to_sp.get(r["target_prop_id"]) if r["target_type"] == "PROP" else None
                sr = conn.execute(
                    "INSERT INTO std_rel (std_id, rel_code, target_type, target_prop_id, target_rel_id, explain) VALUES (%s,%s,%s,%s,%s,%s) RETURNING rel_id",
                    (std_id, r["rel_code"], r["target_type"], tpid, trid, r.get("reason") or ""),
                ).fetchone()
                srid = int(sr["rel_id"])
                for pid in r["premise_prop_ids"]:
                    if pid in fp_to_sp:
                        conn.execute("INSERT INTO std_rel_arg (rel_id, std_prop_id) VALUES (%s,%s)", (srid, fp_to_sp[pid]))
                fr_to_sr[r["rel_id"]] = srid
                rem.remove(r)
                prog = True
            if not prog:
                break

    write_audit(conn, actor["user_id"], actor["active_role"], "CREATE_SAMPLE", "std_annotation", std_id, {"case_id": case_id})
    return get_sample(conn, std_id)


def patch_sample_prop(conn: Connection, std_id: int, data: dict[str, Any]) -> dict[str, Any]:
    s = conn.execute("SELECT s.*, c.reasoning_text FROM std_annotation s JOIN case_doc c ON c.case_id = s.case_id WHERE s.std_id = %s", (std_id,)).fetchone()
    if not s:
        raise ApiError(404, "NOT_FOUND", "标准样例不存在。")
    labels_by_id, _, labels_dict, _ = load_guide_defs(conn, s["version_id"])
    items = apply_prop_ops(conn, "std_prop", std_id, s["reasoning_text"], labels_by_id, labels_dict, list(data.get("ops") or []), has_explain=True)
    return {"items": items}


def patch_sample_rel(conn: Connection, std_id: int, data: dict[str, Any]) -> dict[str, Any]:
    s = conn.execute("SELECT * FROM std_annotation WHERE std_id = %s", (std_id,)).fetchone()
    if not s:
        raise ApiError(404, "NOT_FOUND", "标准样例不存在。")
    _, rel_types_by_code, labels_dict, _ = load_guide_defs(conn, s["version_id"])
    items = load_prop_items(conn, "std_prop", std_id, labels_dict)
    rels = apply_rel_ops(conn, "std_rel", "std_rel_arg", "std_id", "std_prop_id", std_id, items, rel_types_by_code, list(data.get("ops") or []), has_explain=True)
    return {"rels": rels}


def transition_sample(conn: Connection, actor: dict, std_id: int, action: str) -> dict[str, Any]:
    s = conn.execute("SELECT * FROM std_annotation WHERE std_id = %s", (std_id,)).fetchone()
    if not s:
        raise ApiError(404, "NOT_FOUND", "标准样例不存在。")
    if action == "publish":
        if not StageMachine.can_transition_std(s["status"], "PUBLISHED") and s["status"] != "PUBLISHED":
            raise ApiError(409, "INVALID_TRANSITION", "无法发布该标准样例。")
        _, _, labels_dict, _ = load_guide_defs(conn, s["version_id"])
        items = load_prop_items(conn, "std_prop", std_id, labels_dict)
        if not items:
            raise ApiError(422, "EMPTY_SAMPLE", "发布前请至少标注 1 条标准命题或非论证成分。")
        _, by_lbl, by_rel, _ = load_kp_resolver(conn)
        cnts: dict[int, int] = {}
        for it in items:
            kid = by_lbl.get(it["label_code"])
            if kid:
                cnts[kid] = cnts.get(kid, 0) + 1
        for r in conn.execute("SELECT rel_code FROM std_rel WHERE std_id = %s", (std_id,)).fetchall():
            kid = by_rel.get(r["rel_code"])
            if kid:
                cnts[kid] = cnts.get(kid, 0) + 1
        conn.execute("DELETE FROM std_annotation_kp WHERE std_id = %s", (std_id,))
        for kid, cnt in cnts.items():
            conn.execute("INSERT INTO std_annotation_kp (std_id, kp_id, hit_count) VALUES (%s,%s,%s)", (std_id, kid, cnt))
        conn.execute("UPDATE std_annotation SET status = 'PUBLISHED', published_at = COALESCE(published_at, now()) WHERE std_id = %s", (std_id,))
    elif action == "off":
        conn.execute("UPDATE std_annotation SET status = 'OFF' WHERE std_id = %s", (std_id,))
    else:
        raise ApiError(400, "VALIDATION_FAILED", "无效操作。")
    write_audit(conn, actor["user_id"], actor["active_role"], f"SAMPLE_{action.upper()}", "std_annotation", std_id, {})
    return get_sample(conn, std_id)


# ---------- 练习中心与作答 ----------
def list_practice_hub(conn: Connection, user: dict) -> dict[str, Any]:
    uid = user["user_id"]
    exercises = conn.execute(
        """
        SELECT e.*, k.name AS kp_name, c.case_no, c.title AS case_title, s.difficulty, g.version_no,
               (SELECT COUNT(*) FROM attempt a WHERE a.exercise_id = e.exercise_id AND a.student_id = %s AND a.status = 'SUBMITTED') AS done_cnt,
               (SELECT a.attempt_id FROM attempt a WHERE a.exercise_id = e.exercise_id AND a.student_id = %s ORDER BY a.attempt_id DESC LIMIT 1) AS latest_attempt_id,
               (SELECT a.status FROM attempt a WHERE a.exercise_id = e.exercise_id AND a.student_id = %s ORDER BY a.attempt_id DESC LIMIT 1) AS latest_status,
               (SELECT ev.prop_rate FROM evaluation ev JOIN attempt a ON a.attempt_id = ev.attempt_id WHERE a.exercise_id = e.exercise_id AND a.student_id = %s ORDER BY ev.eval_id DESC LIMIT 1) AS last_prop_rate,
               (SELECT ev.rel_rate FROM evaluation ev JOIN attempt a ON a.attempt_id = ev.attempt_id WHERE a.exercise_id = e.exercise_id AND a.student_id = %s ORDER BY ev.eval_id DESC LIMIT 1) AS last_rel_rate
          FROM exercise_target et
          JOIN exercise e ON e.exercise_id = et.exercise_id
          JOIN knowledge_point k ON k.kp_id = e.kp_id
          JOIN std_annotation s ON s.std_id = e.std_id
          JOIN case_doc c ON c.case_id = s.case_id
          JOIN guide_version g ON g.version_id = s.version_id
         WHERE et.student_id = %s AND e.status = 'PUBLISHED'
         ORDER BY done_cnt ASC, e.due_at ASC NULLS LAST
        """,
        (uid, uid, uid, uid, uid, uid),
    ).fetchall()

    # 自由练习：优先推荐覆盖学生薄弱知识点的已发布样例
    weak_kps = {
        r["kp_id"]
        for r in conn.execute(
            "SELECT kp_id FROM mastery_record WHERE student_id = %s AND level = 'WEAK'", (uid,)
        ).fetchall()
    }
    free_rows = conn.execute(
        """
        SELECT s.std_id, s.difficulty, s.note, c.case_no, c.title, c.case_type, g.version_no,
               (SELECT COUNT(*) FROM std_prop p WHERE p.std_id = s.std_id AND p.item_kind = 'PROP') AS prop_cnt,
               (SELECT COUNT(*) FROM std_rel r WHERE r.std_id = s.std_id) AS rel_cnt
          FROM std_annotation s
          JOIN case_doc c ON c.case_id = s.case_id
          JOIN guide_version g ON g.version_id = s.version_id
         WHERE s.status = 'PUBLISHED'
         ORDER BY s.std_id DESC
        """
    ).fetchall()
    kp_hits = conn.execute("SELECT std_id, kp_id FROM std_annotation_kp").fetchall()
    skp_map: dict[int, set[int]] = {}
    for kh in kp_hits:
        skp_map.setdefault(kh["std_id"], set()).add(kh["kp_id"])
    free_list = []
    for r in free_rows:
        d = dict(r)
        d["weak_match_cnt"] = len(skp_map.get(r["std_id"], set()) & weak_kps)
        free_list.append(d)
    free_list.sort(key=lambda x: (-x["weak_match_cnt"], -x["std_id"]))

    history = conn.execute(
        """
        SELECT a.attempt_id, a.exercise_id, a.std_id, a.scope, a.status, a.attempt_no, a.is_late, a.submitted_at,
               c.case_no, c.title, ev.eval_id, ev.prop_rate, ev.rel_rate
          FROM attempt a
          JOIN std_annotation s ON s.std_id = a.std_id
          JOIN case_doc c ON c.case_id = s.case_id
          LEFT JOIN LATERAL (
              SELECT eval_id, prop_rate, rel_rate FROM evaluation WHERE attempt_id = a.attempt_id ORDER BY eval_id DESC LIMIT 1
          ) ev ON true
         WHERE a.student_id = %s
         ORDER BY a.attempt_id DESC
         LIMIT 20
        """,
        (uid,),
    ).fetchall()

    # 正式自查列表（UC18）
    reviews = conn.execute(
        """
        SELECT tc.tc_id, tc.stage, c.case_no, c.title, t.name AS task_name,
               EXISTS(SELECT 1 FROM annotation_prop ap WHERE ap.tc_id = tc.tc_id AND ap.annotator_id = %s AND ap.status = 'SUBMITTED') AS has_prop_sub,
               EXISTS(SELECT 1 FROM annotation_rel ar WHERE ar.tc_id = tc.tc_id AND ar.annotator_id = %s AND ar.status = 'SUBMITTED') AS has_rel_sub,
               (SELECT ev.eval_id FROM evaluation ev WHERE ev.tc_id = tc.tc_id AND ev.user_id = %s AND ev.stage = 'PROP' AND ev.source_type = 'FORMAL' LIMIT 1) AS prop_eval_id,
               (SELECT ev.prop_rate FROM evaluation ev WHERE ev.tc_id = tc.tc_id AND ev.user_id = %s AND ev.stage = 'PROP' AND ev.source_type = 'FORMAL' LIMIT 1) AS prop_rate,
               (SELECT ev.eval_id FROM evaluation ev WHERE ev.tc_id = tc.tc_id AND ev.user_id = %s AND ev.stage = 'REL' AND ev.source_type = 'FORMAL' LIMIT 1) AS rel_eval_id,
               (SELECT ev.rel_rate FROM evaluation ev WHERE ev.tc_id = tc.tc_id AND ev.user_id = %s AND ev.stage = 'REL' AND ev.source_type = 'FORMAL' LIMIT 1) AS rel_rate
          FROM task_assignee ta
          JOIN task_case tc ON tc.tc_id = ta.tc_id
          JOIN case_doc c ON c.case_id = tc.case_id
          JOIN task t ON t.task_id = tc.task_id
         WHERE ta.user_id = %s AND tc.stage IN ('REL_ANNOTATING','WAIT_REL_JUDGE','COMPLETED')
         ORDER BY tc.tc_id DESC
        """,
        (uid, uid, uid, uid, uid, uid, uid),
    ).fetchall()

    return {
        "exercises": [dict(r) for r in exercises],
        "free_samples": free_list,
        "history": [dict(r) for r in history],
        "formal_reviews": [dict(r) for r in reviews],
    }


def start_attempt(conn: Connection, user: dict, data: dict[str, Any]) -> dict[str, Any]:
    uid = user["user_id"]
    ex_id = int(data["exercise_id"]) if data.get("exercise_id") else None
    force_new = bool(data.get("new_attempt", False))
    if ex_id:
        ex = conn.execute("SELECT * FROM exercise WHERE exercise_id = %s AND status = 'PUBLISHED'", (ex_id,)).fetchone()
        if not ex:
            raise ApiError(404, "NOT_FOUND", "练习不存在或未发布。")
        std_id = int(ex["std_id"])
        scope = ex["scope"]
        if not force_new:
            draft = conn.execute(
                "SELECT attempt_id FROM attempt WHERE exercise_id = %s AND student_id = %s AND status = 'DRAFT' ORDER BY attempt_id DESC LIMIT 1",
                (ex_id, uid),
            ).fetchone()
            if draft:
                return get_attempt(conn, draft["attempt_id"], user)
        max_no = conn.execute("SELECT COALESCE(MAX(attempt_no), 0) AS m FROM attempt WHERE exercise_id = %s AND student_id = %s", (ex_id, uid)).fetchone()["m"]
    else:
        std_id = int(data.get("std_id") or 0)
        scope = str(data.get("scope") or "BOTH").upper()
        if scope not in ("PROP", "REL", "BOTH"):
            scope = "BOTH"
        st = conn.execute("SELECT std_id FROM std_annotation WHERE std_id = %s AND status = 'PUBLISHED'", (std_id,)).fetchone()
        if not st:
            raise ApiError(404, "NOT_FOUND", "标准样例不存在或未发布。")
        if not force_new:
            draft = conn.execute(
                "SELECT attempt_id FROM attempt WHERE exercise_id IS NULL AND std_id = %s AND student_id = %s AND status = 'DRAFT' ORDER BY attempt_id DESC LIMIT 1",
                (std_id, uid),
            ).fetchone()
            if draft:
                return get_attempt(conn, draft["attempt_id"], user)
        max_no = conn.execute("SELECT COALESCE(MAX(attempt_no), 0) AS m FROM attempt WHERE exercise_id IS NULL AND std_id = %s AND student_id = %s", (std_id, uid)).fetchone()["m"]

    prop_status = "SKIPPED" if scope == "REL" else "DRAFT"
    row = conn.execute(
        """
        INSERT INTO attempt (exercise_id, std_id, student_id, attempt_no, scope, prop_status, status)
        VALUES (%s,%s,%s,%s,%s,%s,'DRAFT') RETURNING attempt_id
        """,
        (ex_id, std_id, uid, int(max_no) + 1, scope, prop_status),
    ).fetchone()
    return get_attempt(conn, row["attempt_id"], user)


def get_attempt(conn: Connection, attempt_id: int, user: dict) -> dict[str, Any]:
    att = conn.execute(
        """
        SELECT a.*, s.version_id, s.difficulty, s.note AS sample_note,
               c.case_no, c.title, c.case_type, c.reasoning_text, g.version_no,
               e.title AS exercise_title, e.due_at, e.instruction
          FROM attempt a
          JOIN std_annotation s ON s.std_id = a.std_id
          JOIN case_doc c ON c.case_id = s.case_id
          JOIN guide_version g ON g.version_id = s.version_id
          LEFT JOIN exercise e ON e.exercise_id = a.exercise_id
         WHERE a.attempt_id = %s
        """,
        (attempt_id,),
    ).fetchone()
    if not att:
        raise ApiError(404, "NOT_FOUND", "作答记录不存在。")
    if att["student_id"] != user["user_id"] and user["active_role"] not in ("ADMIN", "TEACHER"):
        raise ApiError(403, "FORBIDDEN", "无权查看他人练习作答。")
    _, _, labels_dict, rel_types_dict = load_guide_defs(conn, att["version_id"])
    my_props = load_prop_items(conn, "attempt_prop", attempt_id, labels_dict)
    # 仅在进入关系阶段（REL 或 BOTH 且 prop_status='SUBMITTED'）或已提交时下发标准命题供建关系/比对
    reveal_std_props = (att["scope"] == "REL") or (att["prop_status"] == "SUBMITTED") or (att["status"] == "SUBMITTED")
    std_items = load_prop_items(conn, "std_prop", att["std_id"], labels_dict) if reveal_std_props else []
    std_props_only = [p for p in std_items if p["item_kind"] == "PROP"]
    seq_map = {p["item_id"]: p["seq_no"] for p in std_props_only}
    my_rels = load_rel_items(conn, "attempt_rel", attempt_id, seq_map) if reveal_std_props else []
    positions = compute_auto_layout([p["item_id"] for p in std_props_only], to_rel_records(my_rels), seq_map) if std_props_only else {}
    return {
        "attempt": dict(att),
        "my_props": my_props,
        "std_items": std_items,
        "std_props": std_props_only,
        "my_rels": my_rels,
        "labels": labels_dict,
        "rel_types": rel_types_dict,
        "positions": positions,
    }


def patch_attempt_prop(conn: Connection, attempt_id: int, user: dict, data: dict[str, Any], client_op_id: str | None = None) -> dict[str, Any]:
    att = conn.execute(
        "SELECT a.*, s.version_id, c.reasoning_text FROM attempt a JOIN std_annotation s ON s.std_id = a.std_id JOIN case_doc c ON c.case_id = s.case_id WHERE a.attempt_id = %s FOR UPDATE OF a",
        (attempt_id,),
    ).fetchone()
    if not att or att["student_id"] != user["user_id"]:
        raise ApiError(404, "NOT_FOUND", "作答不存在。")
    if att["status"] != "DRAFT" or att["prop_status"] != "DRAFT":
        raise ApiError(409, "LOCKED", "命题部分已提交，不能再修改。")
    labels_by_id, _, labels_dict, _ = load_guide_defs(conn, att["version_id"])
    if client_op_id and not record_client_op(conn, "ATT_PROP", attempt_id, client_op_id):
        return {"version": att["version"], "items": load_prop_items(conn, "attempt_prop", attempt_id, labels_dict)}
    items = apply_prop_ops(conn, "attempt_prop", attempt_id, att["reasoning_text"], labels_by_id, labels_dict, list(data.get("ops") or []))
    nv = int(att["version"]) + 1
    conn.execute("UPDATE attempt SET version = %s WHERE attempt_id = %s", (nv, attempt_id))
    return {"version": nv, "items": items}


def patch_attempt_rel(conn: Connection, attempt_id: int, user: dict, data: dict[str, Any], client_op_id: str | None = None) -> dict[str, Any]:
    att = conn.execute(
        "SELECT a.*, s.version_id FROM attempt a JOIN std_annotation s ON s.std_id = a.std_id WHERE a.attempt_id = %s FOR UPDATE OF a",
        (attempt_id,),
    ).fetchone()
    if not att or att["student_id"] != user["user_id"]:
        raise ApiError(404, "NOT_FOUND", "作答不存在。")
    if att["status"] != "DRAFT" or (att["scope"] == "BOTH" and att["prop_status"] != "SUBMITTED") or att["scope"] == "PROP":
        raise ApiError(409, "LOCKED", "当前不能编辑关系部分（请先提交命题部分）。")
    _, rel_types_by_code, labels_dict, _ = load_guide_defs(conn, att["version_id"])
    std_items = load_prop_items(conn, "std_prop", att["std_id"], labels_dict)
    seq_map = {p["item_id"]: p["seq_no"] for p in std_items if p["item_kind"] == "PROP"}
    if client_op_id and not record_client_op(conn, "ATT_REL", attempt_id, client_op_id):
        return {"version": att["version"], "rels": load_rel_items(conn, "attempt_rel", attempt_id, seq_map)}
    rels = apply_rel_ops(conn, "attempt_rel", "attempt_rel_arg", "attempt_id", "std_prop_id", attempt_id, std_items, rel_types_by_code, list(data.get("ops") or []))
    nv = int(att["version"]) + 1
    conn.execute("UPDATE attempt SET version = %s WHERE attempt_id = %s", (nv, attempt_id))
    return {"version": nv, "rels": rels}


def _persist_evaluation(
    conn: Connection,
    source_type: str,
    user_id: int,
    stage: str,
    prop_rows: list,
    prop_rate: float | None,
    prop_stats: dict | None,
    rel_rows: list,
    rel_rate: float | None,
    rel_stats: dict | None,
    attempt_id: int | None = None,
    tc_id: int | None = None,
    std_id: int | None = None,
    update_stats: bool = True,
) -> int:
    now = utcnow()
    summary = {}
    if prop_stats is not None:
        summary["prop"] = prop_stats
    if rel_stats is not None:
        summary["rel"] = rel_stats
    ev_id = int(
        conn.execute(
            """
            INSERT INTO evaluation (source_type, attempt_id, tc_id, user_id, stage, std_id, prop_rate, rel_rate, summary, evaluated_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING eval_id
            """,
            (source_type, attempt_id, tc_id, user_id, stage, std_id, prop_rate, rel_rate, Jsonb(summary), now),
        ).fetchone()["eval_id"]
    )
    rules, by_lbl, by_rel, fb_kp = load_kp_resolver(conn)
    touched_kps: set[int] = set()
    all_rows = list(prop_rows) + list(rel_rows)
    for idx, dr in enumerate(all_rows, start=1):
        kid = resolve_diff_kp(rules, by_lbl, by_rel, fb_kp, dr.subject, dr.diff_type, dr.std_code, dr.my_code)
        touched_kps.add(kid)
        conn.execute(
            """
            INSERT INTO diff_item (eval_id, item_no, subject, diff_type, is_match, ref_notation,
                                   std_label_id, my_label_id, std_text, my_text, quote_snippet, kp_id, hint)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (ev_id, idx, dr.subject, dr.diff_type, dr.is_match, (dr.ref_notation or "")[:120],
             dr.std_label_id, dr.my_label_id, dr.std_text, dr.my_text, dr.quote_snippet, kid, dr.hint),
        )
        if update_stats:
            bump_daily_stats(conn, now.date(), user_id, kid, source_type, dr.diff_type, dr.is_match)
    if update_stats and source_type == "PRACTICE":
        for kid in touched_kps:
            recalc_mastery(conn, user_id, kid)
    return ev_id


def submit_attempt_prop_part(conn: Connection, attempt_id: int, user: dict) -> dict[str, Any]:
    att = conn.execute(
        "SELECT a.*, s.version_id, c.reasoning_text FROM attempt a JOIN std_annotation s ON s.std_id = a.std_id JOIN case_doc c ON c.case_id = s.case_id WHERE a.attempt_id = %s FOR UPDATE OF a",
        (attempt_id,),
    ).fetchone()
    if not att or att["student_id"] != user["user_id"]:
        raise ApiError(404, "NOT_FOUND", "作答不存在。")
    if att["status"] != "DRAFT" or att["prop_status"] != "DRAFT":
        raise ApiError(409, "LOCKED", "命题部分已提交。")
    if att["scope"] == "PROP":
        return submit_attempt(conn, attempt_id, user, {})

    _, _, labels_dict, _ = load_guide_defs(conn, att["version_id"])
    my_items = load_prop_items(conn, "attempt_prop", attempt_id, labels_dict)
    pending = [x["item_id"] for x in my_items if x["item_kind"] == "PROP" and x["state"] == "PENDING"]
    if pending:
        raise ApiError(422, "HAS_PENDING", "仍有待定性命题未完成标签选择，请定性后再进入关系阶段。", details={"pending_ids": pending})
    std_items = load_prop_items(conn, "std_prop", att["std_id"], labels_dict)
    eta = get_config_float(conn, "prop_iou_threshold", 0.6)
    p_rows, p_rate, p_stats = compare_propositions(att["reasoning_text"], to_span_items(my_items), to_span_items(std_items), iou_threshold=eta)
    conn.execute("UPDATE attempt SET prop_status = 'SUBMITTED', version = version + 1 WHERE attempt_id = %s", (attempt_id,))
    # 写入阶段性预览评判（不计入掌握度，等最终提交再统一计入避免重复统计）
    conn.execute("DELETE FROM evaluation WHERE attempt_id = %s AND stage = 'PROP'", (attempt_id,))
    ev_id = _persist_evaluation(conn, "PRACTICE", user["user_id"], "PROP", p_rows, p_rate, p_stats, [], None, None, attempt_id=attempt_id, std_id=att["std_id"], update_stats=False)
    return {"attempt_id": attempt_id, "prop_eval_id": ev_id, "prop_rate": p_rate, "prop_stats": p_stats, "message": "命题部分已核对完成，已切换为标准命题，请继续完成关系标注！"}


def submit_attempt(conn: Connection, attempt_id: int, user: dict, data: dict[str, Any]) -> dict[str, Any]:
    att = conn.execute(
        """
        SELECT a.*, s.version_id, c.reasoning_text, e.due_at
          FROM attempt a
          JOIN std_annotation s ON s.std_id = a.std_id
          JOIN case_doc c ON c.case_id = s.case_id
          LEFT JOIN exercise e ON e.exercise_id = a.exercise_id
         WHERE a.attempt_id = %s FOR UPDATE OF a
        """,
        (attempt_id,),
    ).fetchone()
    if not att or att["student_id"] != user["user_id"]:
        raise ApiError(404, "NOT_FOUND", "作答不存在。")
    if att["status"] != "DRAFT":
        raise ApiError(409, "ALREADY_SUBMITTED", "该次作答已提交。")
    _, _, labels_dict, _ = load_guide_defs(conn, att["version_id"])
    eta = get_config_float(conn, "prop_iou_threshold", 0.6)

    p_rows, p_rate, p_stats = [], None, None
    r_rows, r_rate, r_stats = [], None, None
    std_items = load_prop_items(conn, "std_prop", att["std_id"], labels_dict)
    std_props_only = [p for p in std_items if p["item_kind"] == "PROP"]
    seq_map = {p["item_id"]: p["seq_no"] for p in std_props_only}

    if att["scope"] in ("PROP", "BOTH"):
        my_items = load_prop_items(conn, "attempt_prop", attempt_id, labels_dict)
        pending = [x["item_id"] for x in my_items if x["item_kind"] == "PROP" and x["state"] == "PENDING"]
        if pending:
            raise ApiError(422, "HAS_PENDING", "仍有待定性命题未完成标签选择。", details={"pending_ids": pending})
        p_rows, p_rate, p_stats = compare_propositions(att["reasoning_text"], to_span_items(my_items), to_span_items(std_items), iou_threshold=eta)

    if att["scope"] in ("REL", "BOTH"):
        my_rels = load_rel_items(conn, "attempt_rel", attempt_id, seq_map)
        std_rels = load_rel_items(conn, "std_rel", att["std_id"], seq_map)
        r_rows, r_rate, r_stats = compare_relations(to_rel_records(my_rels), to_rel_records(std_rels), seq_map)

    now = utcnow()
    is_late = bool(att["due_at"] and now > att["due_at"])
    spent = int(data.get("spent_sec") or max(1, int((now - att["started_at"]).total_seconds())))
    conn.execute(
        """
        UPDATE attempt SET status = 'SUBMITTED',
               prop_status = CASE WHEN prop_status = 'DRAFT' THEN 'SUBMITTED' ELSE prop_status END,
               is_late = %s, submitted_at = %s, spent_sec = %s, version = version + 1
         WHERE attempt_id = %s
        """,
        (is_late, now, spent, attempt_id),
    )
    # 清除阶段性临时 PROP 评判，写入最终评判并更新掌握度与日汇总
    conn.execute("DELETE FROM evaluation WHERE attempt_id = %s", (attempt_id,))
    ev_id = _persist_evaluation(
        conn, "PRACTICE", user["user_id"], att["scope"],
        p_rows, p_rate, p_stats, r_rows, r_rate, r_stats,
        attempt_id=attempt_id, std_id=att["std_id"], update_stats=True,
    )
    return {"attempt_id": attempt_id, "eval_id": ev_id, "prop_rate": p_rate, "rel_rate": r_rate, "is_late": is_late}


def get_evaluation(conn: Connection, eval_id: int, user: dict) -> dict[str, Any]:
    ev = conn.execute("SELECT * FROM evaluation WHERE eval_id = %s", (eval_id,)).fetchone()
    if not ev:
        raise ApiError(404, "NOT_FOUND", "评判报告不存在。")
    if ev["user_id"] != user["user_id"] and user["active_role"] not in ("ADMIN", "TEACHER"):
        raise ApiError(403, "FORBIDDEN", "无权查看他人评判报告。")
    diffs = [
        dict(r)
        for r in conn.execute(
            """
            SELECT d.*, k.name AS kp_name, k.kp_code
              FROM diff_item d
              JOIN knowledge_point k ON k.kp_id = d.kp_id
             WHERE d.eval_id = %s
             ORDER BY d.subject, d.is_match ASC, d.item_no
            """,
            (eval_id,),
        ).fetchall()
    ]
    meta = {}
    if ev["std_id"]:
        m = conn.execute(
            "SELECT c.case_no, c.title, c.reasoning_text, g.version_no FROM std_annotation s JOIN case_doc c ON c.case_id = s.case_id JOIN guide_version g ON g.version_id = s.version_id WHERE s.std_id = %s",
            (ev["std_id"],),
        ).fetchone()
        if m:
            meta = dict(m)
    elif ev["tc_id"]:
        m = conn.execute(
            "SELECT c.case_no, c.title, c.reasoning_text, g.version_no, t.name AS task_name FROM task_case tc JOIN case_doc c ON c.case_id = tc.case_id JOIN task t ON t.task_id = tc.task_id JOIN guide_version g ON g.version_id = t.guide_version_id WHERE tc.tc_id = %s",
            (ev["tc_id"],),
        ).fetchone()
        if m:
            meta = dict(m)
    return {"evaluation": dict(ev), "meta": meta, "diffs": diffs}


def get_personal_mastery(conn: Connection, user: dict) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT k.kp_id, k.kp_code, k.name, k.module, k.description,
               COALESCE(m.window_cnt, 0) AS window_cnt,
               COALESCE(m.window_correct_cnt, 0) AS window_correct_cnt,
               COALESCE(m.total_cnt, 0) AS total_cnt,
               m.master_rate,
               COALESCE(m.level, 'INSUFFICIENT') AS level,
               m.last_error_at
          FROM knowledge_point k
          LEFT JOIN mastery_record m ON m.kp_id = k.kp_id AND m.student_id = %s
         WHERE k.status = 'ACTIVE'
         ORDER BY
            CASE COALESCE(m.level, 'INSUFFICIENT')
                WHEN 'WEAK' THEN 1 WHEN 'FAIR' THEN 2 WHEN 'MASTERED' THEN 3 ELSE 4
            END,
            COALESCE(m.master_rate, 999), k.order_no
        """,
        (user["user_id"],),
    ).fetchall()
    return {"items": [dict(r) for r in rows]}


def ask_diff_question(conn: Connection, eval_id: int, user: dict, content: str) -> dict[str, Any]:
    txt = (content or "").strip()
    if not txt:
        raise ApiError(400, "VALIDATION_FAILED", "请输入提问内容。")
    ev = conn.execute("SELECT eval_id, user_id, std_id, tc_id FROM evaluation WHERE eval_id = %s", (eval_id,)).fetchone()
    if not ev:
        raise ApiError(404, "NOT_FOUND", "评判报告不存在。")
    row = conn.execute(
        "INSERT INTO feedback_message (msg_type, ref_id, sender_id, content) VALUES ('DIFF_Q', %s, %s, %s) RETURNING *",
        (eval_id, user["user_id"], txt),
    ).fetchone()
    return dict(row)


def generate_formal_evaluations(conn: Connection, tc_id: int, stage: str) -> int:
    """由 Worker 在 STAGE_FINALIZED 时调用：为本案所有已提交标注员生成匿名正式自查评判（UC18）。"""
    tc = conn.execute(
        """
        SELECT tc.tc_id, tc.stage, t.guide_version_id, c.reasoning_text, c.case_no
          FROM task_case tc
          JOIN task t ON t.task_id = tc.task_id
          JOIN case_doc c ON c.case_id = tc.case_id
         WHERE tc.tc_id = %s
        """,
        (tc_id,),
    ).fetchone()
    if not tc:
        return 0
    _, _, labels_dict, _ = load_guide_defs(conn, tc["guide_version_id"])
    final_items = load_prop_items(conn, "final_prop", tc_id, labels_dict)
    created = 0

    if stage == "PROP":
        eta = get_config_float(conn, "prop_iou_threshold", 0.6)
        aps = conn.execute("SELECT ap_id, annotator_id FROM annotation_prop WHERE tc_id = %s AND status = 'SUBMITTED'", (tc_id,)).fetchall()
        for ap in aps:
            exists = conn.execute(
                "SELECT 1 FROM evaluation WHERE tc_id = %s AND user_id = %s AND stage = 'PROP' AND source_type = 'FORMAL'",
                (tc_id, ap["annotator_id"]),
            ).fetchone()
            if exists:
                continue
            mine = load_prop_items(conn, "annotation_prop_item", ap["ap_id"], labels_dict)
            p_rows, p_rate, p_stats = compare_propositions(tc["reasoning_text"], to_span_items(mine), to_span_items(final_items), iou_threshold=eta)
            _persist_evaluation(conn, "FORMAL", ap["annotator_id"], "PROP", p_rows, p_rate, p_stats, [], None, None, tc_id=tc_id, update_stats=True)
            created += 1
    elif stage == "REL":
        seq_map = {p["item_id"]: p["seq_no"] for p in final_items if p["item_kind"] == "PROP"}
        final_rels = load_rel_items(conn, "final_rel", tc_id, seq_map)
        ars = conn.execute("SELECT ar_id, annotator_id FROM annotation_rel WHERE tc_id = %s AND status = 'SUBMITTED'", (tc_id,)).fetchall()
        for ar in ars:
            exists = conn.execute(
                "SELECT 1 FROM evaluation WHERE tc_id = %s AND user_id = %s AND stage = 'REL' AND source_type = 'FORMAL'",
                (tc_id, ar["annotator_id"]),
            ).fetchone()
            if exists:
                continue
            mine = load_rel_items(conn, "annotation_rel_item", ar["ar_id"], seq_map)
            r_rows, r_rate, r_stats = compare_relations(to_rel_records(mine), to_rel_records(final_rels), seq_map)
            _persist_evaluation(conn, "FORMAL", ar["annotator_id"], "REL", [], None, None, r_rows, r_rate, r_stats, tc_id=tc_id, update_stats=True)
            created += 1
    return created
