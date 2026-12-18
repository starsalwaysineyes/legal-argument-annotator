"""命题与关系裁定及待专家裁决服务（UC12 / UC13 / PropJudge.* / RelJudge.* / Expert.*）。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from psycopg import Connection
from psycopg.errors import ExclusionViolation
from psycopg.types.json import Jsonb

from app.domain.comparer import cluster_prop_candidates
from app.domain.notation import canonical_keys, format_notations
from app.domain.rule_validator import RuleValidator
from app.service.common import (
    enqueue_outbox,
    load_guide_defs,
    load_prop_items,
    load_rel_items,
    renumber_props,
    to_rel_records,
    to_span_items,
    write_audit,
)
from app.service.errors import ApiError


def _load_tc_for_judge(conn: Connection, tc_id: int, user: dict) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT tc.tc_id, tc.task_id, tc.case_id, tc.judge_id, tc.stage, tc.deadline,
               t.name AS task_name, t.guide_version_id, g.version_no,
               c.case_no, c.title, c.case_type, c.reasoning_text, ju.name AS judge_name
          FROM task_case tc
          JOIN task t ON t.task_id = tc.task_id
          JOIN guide_version g ON g.version_id = t.guide_version_id
          JOIN case_doc c ON c.case_id = tc.case_id
          LEFT JOIN app_user ju ON ju.user_id = tc.judge_id
         WHERE tc.tc_id = %s
        """,
        (tc_id,),
    ).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "任务文书不存在。")
    if user["active_role"] not in ("ADMIN", "TEACHER") and row["judge_id"] != user["user_id"]:
        raise ApiError(403, "FORBIDDEN", "您不是该文书的指定裁定者。")
    return dict(row)


def _ensure_adj(conn: Connection, tc_id: int, stage: str, judge_id: int | None) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM adjudication WHERE tc_id = %s AND stage = %s", (tc_id, stage)).fetchone()
    if row is None:
        row = conn.execute(
            "INSERT INTO adjudication (tc_id, stage, judge_id, status) VALUES (%s,%s,%s,'IN_PROGRESS') RETURNING *",
            (tc_id, stage, judge_id),
        ).fetchone()
    return dict(row)


def _rel_group_key(notation: str) -> str:
    if len(notation) <= 140:
        return f"R:{notation}"
    h = hashlib.sha1(notation.encode("utf-8")).hexdigest()[:12]
    return f"R:{notation[:120]}#{h}"


def list_judge_queue(conn: Connection, user: dict) -> list[dict]:
    if user["active_role"] in ("ADMIN", "TEACHER"):
        where, params = "tc.stage IN ('WAIT_PROP_JUDGE','WAIT_REL_JUDGE','COMPLETED')", ()
    else:
        where, params = "tc.judge_id = %s AND tc.stage IN ('WAIT_PROP_JUDGE','WAIT_REL_JUDGE','COMPLETED')", (user["user_id"],)
    rows = conn.execute(
        f"""
        SELECT tc.tc_id, tc.stage, tc.deadline, t.name AS task_name, c.case_no, c.title, c.case_type,
               g.version_no, ju.name AS judge_name,
               (SELECT COUNT(*) FROM expert_case ec WHERE ec.tc_id = tc.tc_id AND ec.status = 'OPEN') AS open_expert_cnt,
               (SELECT COUNT(*) FROM task_assignee ta WHERE ta.tc_id = tc.tc_id) AS assignee_cnt
          FROM task_case tc
          JOIN task t ON t.task_id = tc.task_id
          JOIN case_doc c ON c.case_id = tc.case_id
          JOIN guide_version g ON g.version_id = t.guide_version_id
          LEFT JOIN app_user ju ON ju.user_id = tc.judge_id
         WHERE {where}
         ORDER BY (tc.stage = 'COMPLETED') ASC, tc.deadline ASC NULLS LAST, tc.tc_id
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def _build_prop_groups(conn: Connection, tc_id: int, labels_dict: list[dict], reasoning_text: str):
    aps = conn.execute(
        """
        SELECT ap.ap_id, ap.annotator_id, u.name
          FROM annotation_prop ap
          JOIN app_user u ON u.user_id = ap.annotator_id
         WHERE ap.tc_id = %s AND ap.status = 'SUBMITTED'
         ORDER BY u.user_no
        """,
        (tc_id,),
    ).fetchall()
    annotators = [{"user_id": a["annotator_id"], "name": a["name"]} for a in aps]
    by_user = {}
    for a in aps:
        items = load_prop_items(conn, "annotation_prop_item", a["ap_id"], labels_dict)
        by_user[a["annotator_id"]] = to_span_items(items)
    clusters = cluster_prop_candidates(by_user)
    groups = []
    for cl in clusters:
        entries = {}
        for uid, sp in cl["entries"].items():
            entries[str(uid)] = {
                "user_id": uid,
                "item_kind": sp.item_kind,
                "char_start": sp.char_start,
                "char_end": sp.char_end,
                "label_id": sp.label_id,
                "label_code": sp.label_code,
                "label_name": sp.label_name,
                "root_code": sp.root_code,
                "quote": sp.quote,
            }
        groups.append({
            "group_key": cl["group_key"],
            "char_start": cl["char_start"],
            "char_end": cl["char_end"],
            "quote": reasoning_text[cl["char_start"]:cl["char_end"]],
            "unanimous": cl["unanimous"],
            "entries": entries,
        })
    return annotators, groups


def _build_rel_groups(conn: Connection, tc_id: int, seq_map: dict[int, int]):
    ars = conn.execute(
        """
        SELECT ar.ar_id, ar.annotator_id, u.name
          FROM annotation_rel ar
          JOIN app_user u ON u.user_id = ar.annotator_id
         WHERE ar.tc_id = %s AND ar.status = 'SUBMITTED'
         ORDER BY u.user_no
        """,
        (tc_id,),
    ).fetchall()
    annotators = [{"user_id": a["annotator_id"], "name": a["name"]} for a in ars]
    all_uids = [a["user_id"] for a in annotators]
    bucket: dict[str, dict[str, Any]] = {}

    for a in ars:
        uid = a["annotator_id"]
        rels = load_rel_items(conn, "annotation_rel_item", a["ar_id"], seq_map)
        recs = to_rel_records(rels)
        nots = format_notations(recs, seq_map)
        ckeys = canonical_keys(recs, seq_map)
        for r in rels:
            nt = nots[r["rel_id"]]
            gk = _rel_group_key(nt)
            target_gk = _rel_group_key(nots[r["target_rel_id"]]) if r["target_type"] == "REL" and r["target_rel_id"] in nots else None
            entry = {
                "rel_code": r["rel_code"],
                "premise_prop_ids": r["premise_prop_ids"],
                "target_type": r["target_type"],
                "target_prop_id": r["target_prop_id"],
                "target_group_key": target_gk,
                "notation": nt,
            }
            if gk not in bucket:
                bucket[gk] = {
                    "group_key": gk,
                    "notation": nt,
                    "rel_code": r["rel_code"],
                    "payload": entry,
                    "supporters": [],
                    "canonical": json.dumps(ckeys[r["rel_id"]], ensure_ascii=False),
                }
            if uid not in bucket[gk]["supporters"]:
                bucket[gk]["supporters"].append(uid)

    groups = []
    for g in sorted(bucket.values(), key=lambda x: (x["rel_code"], x["notation"])):
        g["unanimous"] = bool(all_uids) and len(g["supporters"]) == len(all_uids)
        groups.append(g)
    return annotators, groups


def get_compare_view(conn: Connection, tc_id: int, stage: str, user: dict) -> dict[str, Any]:
    if stage not in ("PROP", "REL"):
        raise ApiError(400, "VALIDATION_FAILED", "stage 仅支持 PROP 或 REL。")
    ctx = _load_tc_for_judge(conn, tc_id, user)
    expected = "WAIT_PROP_JUDGE" if stage == "PROP" else "WAIT_REL_JUDGE"
    readonly = ctx["stage"] != expected
    _, _, labels_dict, rel_types_dict = load_guide_defs(conn, ctx["guide_version_id"])
    adj = _ensure_adj(conn, tc_id, stage, ctx["judge_id"])

    decs = conn.execute("SELECT * FROM adjudication_decision WHERE adj_id = %s", (adj["adj_id"],)).fetchall()
    dec_map = {d["group_key"]: dict(d) for d in decs}
    experts = [
        dict(e)
        for e in conn.execute("SELECT * FROM expert_case WHERE tc_id = %s AND stage = %s ORDER BY ec_id", (tc_id, stage)).fetchall()
    ]
    messages = [
        dict(m)
        for m in conn.execute(
            """
            SELECT fm.*, u.name AS sender_name FROM feedback_message fm
              JOIN app_user u ON u.user_id = fm.sender_id
             WHERE fm.msg_type = 'REL_MSG' AND fm.ref_id = %s ORDER BY fm.created_at DESC
            """,
            (tc_id,),
        ).fetchall()
    ]

    if stage == "PROP":
        annotators, groups = _build_prop_groups(conn, tc_id, labels_dict, ctx["reasoning_text"])
        final_items = load_prop_items(conn, "final_prop", tc_id, labels_dict) if readonly else []
        return {
            "task_case": ctx, "stage": stage, "adjudication": adj, "readonly": readonly,
            "annotators": annotators, "groups": groups, "decisions": dec_map,
            "experts": experts, "labels": labels_dict, "final_items": final_items,
            "messages": messages,
        }
    else:
        final_items = load_prop_items(conn, "final_prop", tc_id, labels_dict)
        props_only = [p for p in final_items if p["item_kind"] == "PROP"]
        seq_map = {p["item_id"]: p["seq_no"] for p in props_only}
        annotators, groups = _build_rel_groups(conn, tc_id, seq_map)
        final_rels = load_rel_items(conn, "final_rel", tc_id, seq_map) if ctx["stage"] == "COMPLETED" else []
        return {
            "task_case": ctx, "stage": stage, "adjudication": adj, "readonly": readonly,
            "annotators": annotators, "groups": groups, "decisions": dec_map,
            "experts": experts, "labels": labels_dict, "rel_types": rel_types_dict,
            "final_items": final_items, "props": props_only, "final_rels": final_rels,
            "messages": messages,
        }


def adopt_all_same(conn: Connection, tc_id: int, stage: str, user: dict) -> dict[str, Any]:
    view = get_compare_view(conn, tc_id, stage, user)
    if view["readonly"]:
        raise ApiError(409, "STAGE_LOCKED", "当前阶段不可修改裁定决定。")
    adj_id = view["adjudication"]["adj_id"]
    count = 0
    for g in view["groups"]:
        if not g["unanimous"]:
            continue
        if g["group_key"] in view["decisions"]:
            continue
        if stage == "PROP":
            first = next(iter(g["entries"].values()))
            uids = [int(k) for k in g["entries"].keys()]
            payload = {
                "item_kind": first["item_kind"],
                "char_start": first["char_start"],
                "char_end": first["char_end"],
                "label_id": first["label_id"],
                "source_type": "UNANIMOUS",
            }
        else:
            uids = g["supporters"]
            payload = dict(g["payload"])
            payload["source_type"] = "UNANIMOUS"
        conn.execute(
            """
            INSERT INTO adjudication_decision (adj_id, group_key, decision, adopted_user_ids, payload, reason)
            VALUES (%s,%s,'ADOPT',%s,%s,'全体一致自动采纳')
            ON CONFLICT (adj_id, group_key) DO NOTHING
            """,
            (adj_id, g["group_key"], Jsonb(uids), Jsonb(payload)),
        )
        count += 1
    return {"adopted": count}


def apply_decision(conn: Connection, tc_id: int, stage: str, user: dict, data: dict[str, Any]) -> dict[str, Any]:
    ctx = _load_tc_for_judge(conn, tc_id, user)
    expected = "WAIT_PROP_JUDGE" if stage == "PROP" else "WAIT_REL_JUDGE"
    if ctx["stage"] != expected:
        raise ApiError(409, "STAGE_LOCKED", "当前阶段不可修改裁定决定。")
    adj = _ensure_adj(conn, tc_id, stage, ctx["judge_id"])
    group_key = str(data.get("group_key") or "").strip()
    decision = str(data.get("decision") or "").upper()
    if not group_key or decision not in ("ADOPT", "REDO", "REJECT"):
        raise ApiError(400, "VALIDATION_FAILED", "group_key 与 decision（ADOPT/REDO/REJECT）为必填。")
    payload = dict(data.get("payload") or {})
    adopted_uids = [int(x) for x in (data.get("adopted_user_ids") or [])]
    reason = str(data.get("reason") or "").strip()

    labels_by_id, rel_types_by_code, labels_dict, _ = load_guide_defs(conn, ctx["guide_version_id"])
    if decision in ("ADOPT", "REDO"):
        if stage == "PROP":
            item_kind = str(payload.get("item_kind") or "PROP").upper()
            cs, ce = int(payload["char_start"]), int(payload["char_end"])
            lid = int(payload["label_id"])
            RuleValidator.validate_prop_label(item_kind, "LABELED", lid, labels_by_id)
            RuleValidator.validate_prop_span(ctx["reasoning_text"], cs, ce, [])
            # 检查与其他已采纳/重标裁定项是否重叠
            others = conn.execute(
                "SELECT group_key, payload FROM adjudication_decision WHERE adj_id = %s AND group_key <> %s AND decision IN ('ADOPT','REDO')",
                (adj["adj_id"], group_key),
            ).fetchall()
            for o in others:
                op = o["payload"] or {}
                if "char_start" in op and "char_end" in op:
                    if cs < int(op["char_end"]) and int(op["char_start"]) < ce:
                        raise ApiError(422, "OVERLAP", f"该裁定范围与已裁定项 {o['group_key']} 重叠。")
            payload.setdefault("source_type", "ADOPTED" if decision == "ADOPT" else "JUDGE_REDO")
        else:
            rc = str(payload.get("rel_code") or "").upper()
            if rc not in rel_types_by_code:
                raise ApiError(422, "VALIDATION_FAILED", f"无效的关系类型：{rc}")
            final_items = load_prop_items(conn, "final_prop", tc_id, labels_dict)
            props_by_id = {s.item_id: s for s in to_span_items([p for p in final_items if p["item_kind"] == "PROP"])}
            tt = str(payload.get("target_type") or "PROP").upper()
            tpid = int(payload["target_prop_id"]) if payload.get("target_prop_id") else None
            # 对 target_type == 'REL' 在 submit 阶段解析 target_group_key
            if tt != "REL":
                RuleValidator.validate_relation(
                    rc, [int(x) for x in (payload.get("premise_prop_ids") or [])], tt, tpid, None,
                    props_by_id, [], rel_types_by_code,
                )
            elif not rel_types_by_code[rc].can_target_rel:
                raise ApiError(422, "VALIDATION_FAILED", f"关系类型 {rc} 不能指向另一条关系。")
            payload.setdefault("source_type", "ADOPTED" if decision == "ADOPT" else "JUDGE_REDO")

    row = conn.execute(
        """
        INSERT INTO adjudication_decision (adj_id, group_key, decision, adopted_user_ids, payload, reason, updated_at)
        VALUES (%s,%s,%s,%s,%s,%s,now())
        ON CONFLICT (adj_id, group_key) DO UPDATE SET
            decision = EXCLUDED.decision,
            adopted_user_ids = EXCLUDED.adopted_user_ids,
            payload = EXCLUDED.payload,
            reason = EXCLUDED.reason,
            updated_at = now()
        RETURNING *
        """,
        (adj["adj_id"], group_key, decision, Jsonb(adopted_uids), Jsonb(payload), reason),
    ).fetchone()
    return dict(row)


def refer_expert(conn: Connection, tc_id: int, stage: str, user: dict, data: dict[str, Any]) -> dict[str, Any]:
    ctx = _load_tc_for_judge(conn, tc_id, user)
    group_key = str(data.get("group_key") or "").strip()
    desc = str(data.get("description") or "").strip()
    if not group_key or not desc:
        raise ApiError(400, "VALIDATION_FAILED", "请填写分组键和分歧说明。")
    snap = dict(data.get("snapshot") or {})
    row = conn.execute(
        """
        INSERT INTO expert_case (tc_id, stage, group_key, snapshot, description, status, created_by)
        VALUES (%s,%s,%s,%s,%s,'OPEN',%s) RETURNING *
        """,
        (tc_id, stage, group_key, Jsonb(snap), desc, user["user_id"]),
    ).fetchone()
    adj = _ensure_adj(conn, tc_id, stage, ctx["judge_id"])
    conn.execute(
        """
        INSERT INTO adjudication_decision (adj_id, group_key, decision, reason)
        VALUES (%s,%s,'EXPERT',%s)
        ON CONFLICT (adj_id, group_key) DO UPDATE SET decision = 'EXPERT', reason = EXCLUDED.reason, updated_at = now()
        """,
        (adj["adj_id"], group_key, desc),
    )
    write_audit(conn, user["user_id"], user["active_role"], "REFER_EXPERT", "expert_case", row["ec_id"], {"tc_id": tc_id, "group_key": group_key})
    return dict(row)


def list_expert_cases(conn: Connection, status: str = "") -> list[dict]:
    cond = "ec.status = %s" if status in ("OPEN", "RESOLVED", "WITHDRAWN") else "1=1"
    params = (status,) if status in ("OPEN", "RESOLVED", "WITHDRAWN") else ()
    rows = conn.execute(
        f"""
        SELECT ec.*, c.case_no, c.title, t.name AS task_name, t.guide_version_id, u.name AS creator_name
          FROM expert_case ec
          JOIN task_case tc ON tc.tc_id = ec.tc_id
          JOIN case_doc c ON c.case_id = tc.case_id
          JOIN task t ON t.task_id = tc.task_id
          LEFT JOIN app_user u ON u.user_id = ec.created_by
         WHERE {cond}
         ORDER BY (ec.status = 'OPEN') DESC, ec.ec_id DESC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def resolve_expert(conn: Connection, ec_id: int, user: dict, data: dict[str, Any]) -> dict[str, Any]:
    ec = conn.execute("SELECT * FROM expert_case WHERE ec_id = %s", (ec_id,)).fetchone()
    if ec is None:
        raise ApiError(404, "NOT_FOUND", "待专家裁决记录不存在。")
    if ec["status"] != "OPEN":
        raise ApiError(409, "NOT_OPEN", "该记录已结案或已撤回。")
    action = str(data.get("action") or "RESOLVE").upper()
    if action == "WITHDRAW":
        conn.execute("UPDATE expert_case SET status = 'WITHDRAWN', resolved_at = now() WHERE ec_id = %s", (ec_id,))
        adj = conn.execute("SELECT adj_id FROM adjudication WHERE tc_id = %s AND stage = %s", (ec["tc_id"], ec["stage"])).fetchone()
        if adj:
            conn.execute("DELETE FROM adjudication_decision WHERE adj_id = %s AND group_key = %s AND decision = 'EXPERT'", (adj["adj_id"], ec["group_key"]))
        return {"ec_id": ec_id, "status": "WITHDRAWN"}

    conclusion = dict(data.get("conclusion") or {})
    decision = str(data.get("decision") or "REDO").upper()
    if decision not in ("ADOPT", "REDO", "REJECT"):
        decision = "REDO"
    reason = str(data.get("reason") or "").strip()
    experts = str(data.get("experts") or "").strip()
    if not reason:
        raise ApiError(400, "VALIDATION_FAILED", "请填写专家合议结论理由。")

    conn.execute(
        "UPDATE expert_case SET status = 'RESOLVED', conclusion = %s, reason = %s, experts = %s, resolved_at = now() WHERE ec_id = %s",
        (Jsonb(conclusion), reason, experts, ec_id),
    )
    # 同步写回 adjudication_decision（若裁定仍在进行）
    if conclusion or decision == "REJECT":
        payload = dict(conclusion)
        if decision != "REJECT":
            payload["source_type"] = "EXPERT"
        adj = _ensure_adj(conn, ec["tc_id"], ec["stage"], user["user_id"])
        conn.execute(
            """
            INSERT INTO adjudication_decision (adj_id, group_key, decision, payload, reason, updated_at)
            VALUES (%s,%s,%s,%s,%s,now())
            ON CONFLICT (adj_id, group_key) DO UPDATE SET
                decision = EXCLUDED.decision, payload = EXCLUDED.payload, reason = EXCLUDED.reason, updated_at = now()
            """,
            (adj["adj_id"], ec["group_key"], decision, Jsonb(payload), reason),
        )
    write_audit(conn, user["user_id"], user["active_role"], "RESOLVE_EXPERT", "expert_case", ec_id, {"experts": experts})
    return {"ec_id": ec_id, "status": "RESOLVED"}


def submit_adjudication(conn: Connection, tc_id: int, stage: str, user: dict, ip_addr: str = "") -> dict[str, Any]:
    view = get_compare_view(conn, tc_id, stage, user)
    if view["readonly"]:
        raise ApiError(409, "STAGE_LOCKED", "该文书当前不在对应裁定阶段，无法提交定稿。")
    # 锁任务文书行
    conn.execute("SELECT tc_id FROM task_case WHERE tc_id = %s FOR UPDATE", (tc_id,))

    open_exp = [e for e in view["experts"] if e["status"] == "OPEN"]
    if open_exp:
        raise ApiError(409, "EXPERT_PENDING", f"仍有 {len(open_exp)} 条待专家裁决未结案，请先录入结论或撤回。", details={"ec_ids": [e["ec_id"] for e in open_exp]})

    decisions = view["decisions"]
    unresolved = [g["group_key"] for g in view["groups"] if g["group_key"] not in decisions or decisions[g["group_key"]]["decision"] == "EXPERT"]
    if unresolved:
        raise ApiError(422, "UNRESOLVED_GROUPS", f"还有 {len(unresolved)} 个候选组尚未作出裁定决定。", details={"group_keys": unresolved[:20]})

    ctx = view["task_case"]
    adj_id = view["adjudication"]["adj_id"]

    if stage == "PROP":
        conn.execute("DELETE FROM final_prop WHERE tc_id = %s", (tc_id,))
        for gk, dec in decisions.items():
            if dec["decision"] not in ("ADOPT", "REDO"):
                continue
            p = dec["payload"] or {}
            cs, ce = int(p["char_start"]), int(p["char_end"])
            quote = ctx["reasoning_text"][cs:ce]
            src_type = p.get("source_type") or ("ADOPTED" if dec["decision"] == "ADOPT" else "JUDGE_REDO")
            if src_type not in ("UNANIMOUS", "ADOPTED", "JUDGE_REDO", "EXPERT"):
                src_type = "ADOPTED"
            try:
                with conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO final_prop (
                            tc_id, item_kind, seq_no, char_start, char_end, quote, label_id,
                            source_type, source_user_ids, reason, decided_by
                        ) VALUES (%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s)
                        """,
                        (tc_id, p["item_kind"], cs, ce, quote, int(p["label_id"]), src_type, Jsonb(dec.get("adopted_user_ids") or []), dec.get("reason") or "", user["user_id"]),
                    )
            except ExclusionViolation:
                raise ApiError(422, "OVERLAP", f"裁定定稿时检测到区间重叠（{gk}），请调整后重试。")
        renumber_props(conn, "final_prop", tc_id)
        conn.execute("UPDATE task_case SET stage = 'REL_ANNOTATING', version = version + 1 WHERE tc_id = %s", (tc_id,))
        conn.execute("UPDATE adjudication SET status = 'DONE', finished_at = now(), updated_at = now() WHERE adj_id = %s", (adj_id,))
        # 为原标注员预建关系草稿
        anns = conn.execute("SELECT user_id FROM task_assignee WHERE tc_id = %s", (tc_id,)).fetchall()
        for a in anns:
            conn.execute(
                "INSERT INTO annotation_rel (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) ON CONFLICT DO NOTHING",
                (tc_id, a["user_id"]),
            )
        enqueue_outbox(conn, "STAGE_FINALIZED", {"tcId": tc_id, "stage": "PROP", "caseNo": ctx["case_no"]}, dedup_key=f"tc:{tc_id}:final:PROP")
        new_stage = "REL_ANNOTATING"
    else:
        conn.execute("DELETE FROM final_rel WHERE tc_id = %s", (tc_id,))
        accepted = {gk: dec for gk, dec in decisions.items() if dec["decision"] in ("ADOPT", "REDO")}
        gk_to_rel_id: dict[str, int] = {}
        remaining = dict(accepted)
        while remaining:
            progressed = False
            for gk in list(remaining.keys()):
                dec = remaining[gk]
                p = dec["payload"] or {}
                tt = str(p.get("target_type") or "PROP").upper()
                tpid = int(p["target_prop_id"]) if p.get("target_prop_id") else None
                trid = None
                if tt == "REL":
                    tgk = p.get("target_group_key")
                    if tgk in gk_to_rel_id:
                        trid = gk_to_rel_id[tgk]
                    elif tgk in remaining:
                        continue
                    else:
                        raise ApiError(422, "MISSING_TARGET_REL", f"反对关系 {gk} 指向的目标关系 {tgk} 未被采纳，请同步舍弃或修改（RelJudge.Depend）。")
                src_type = p.get("source_type") or ("ADOPTED" if dec["decision"] == "ADOPT" else "JUDGE_REDO")
                if src_type not in ("UNANIMOUS", "ADOPTED", "JUDGE_REDO", "EXPERT"):
                    src_type = "ADOPTED"
                row = conn.execute(
                    """
                    INSERT INTO final_rel (
                        tc_id, rel_code, target_type, target_prop_id, target_rel_id,
                        source_type, source_user_ids, reason, decided_by
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING rel_id
                    """,
                    (tc_id, p["rel_code"], tt, tpid if tt == "PROP" else None, trid, src_type, Jsonb(dec.get("adopted_user_ids") or []), dec.get("reason") or "", user["user_id"]),
                ).fetchone()
                rid = int(row["rel_id"])
                for pid in p.get("premise_prop_ids") or []:
                    conn.execute("INSERT INTO final_rel_arg (rel_id, final_prop_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (rid, int(pid)))
                gk_to_rel_id[gk] = rid
                del remaining[gk]
                progressed = True
            if not progressed:
                raise ApiError(422, "REL_CYCLE", "待定稿的反对关系存在循环引用，无法定稿。")

        conn.execute("UPDATE task_case SET stage = 'COMPLETED', version = version + 1 WHERE tc_id = %s", (tc_id,))
        conn.execute("UPDATE adjudication SET status = 'DONE', finished_at = now(), updated_at = now() WHERE adj_id = %s", (adj_id,))
        # 检查整个任务是否全部完成
        left = int(conn.execute("SELECT COUNT(*) AS c FROM task_case WHERE task_id = %s AND stage <> 'COMPLETED'", (ctx["task_id"],)).fetchone()["c"])
        if left == 0:
            conn.execute("UPDATE task SET status = 'COMPLETED' WHERE task_id = %s", (ctx["task_id"],))
        enqueue_outbox(conn, "STAGE_FINALIZED", {"tcId": tc_id, "stage": "REL", "caseNo": ctx["case_no"]}, dedup_key=f"tc:{tc_id}:final:REL")
        new_stage = "COMPLETED"

    write_audit(conn, user["user_id"], user["active_role"], f"SUBMIT_ADJ_{stage}", "task_case", tc_id, {"new_stage": new_stage}, ip_addr)
    return {"stage": new_stage, "message": "命题已定稿，已自动开放关系标注！" if stage == "PROP" else "关系已定稿，该文书已完成全部标注流程！"}


def post_guide_feedback(conn: Connection, tc_id: int, user: dict, content: str) -> dict[str, Any]:
    txt = (content or "").strip()
    if not txt:
        raise ApiError(400, "VALIDATION_FAILED", "反馈内容不能为空。")
    ctx = _load_tc_for_judge(conn, tc_id, user)
    row = conn.execute(
        "INSERT INTO feedback_message (msg_type, ref_id, sender_id, content) VALUES ('GUIDE_FB', %s, %s, %s) RETURNING *",
        (ctx["guide_version_id"], user["user_id"], f"[{ctx['case_no']}] {txt}"),
    ).fetchone()
    return dict(row)
