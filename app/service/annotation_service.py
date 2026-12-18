"""正式命题标注、关系标注、论证图布局与标签检索服务（UC06 / UC07 / UC08 / UC09）。"""
from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg.errors import ExclusionViolation
from psycopg.types.json import Jsonb

from app.db import PgUnitOfWork
from app.domain.layout import compute_auto_layout
from app.domain.model import SubmitCode
from app.domain.notation import find_dependent_relations, format_notations
from app.domain.policy import DefaultSubmissionPolicy
from app.domain.rule_validator import RuleValidator, ValidationError
from app.domain.submission_service import PropSubmissionServiceImpl
from app.infra.repo.submission_repo import OutboxRepoImpl, PropAnnotationRepoImpl, TaskCaseRepoImpl
from app.service.common import (
    enqueue_outbox,
    load_guide_defs,
    load_prop_items,
    load_rel_items,
    record_client_op,
    renumber_props,
    to_rel_records,
    to_span_items,
    utcnow,
    write_audit,
)
from app.service.errors import ApiError


def _load_tc_context(conn: Connection, tc_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT tc.tc_id, tc.task_id, tc.case_id, tc.judge_id, tc.stage, tc.deadline, tc.version AS tc_version,
               t.name AS task_name, t.guide_version_id, g.version_no,
               c.case_no, c.title, c.case_type, c.court, c.judged_at, c.full_text, c.reasoning_text,
               c.reasoning_start, c.reasoning_end, ju.name AS judge_name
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
    return dict(row)


def _assert_assigned(conn: Connection, tc_id: int, user_id: int) -> None:
    ok = conn.execute(
        "SELECT 1 FROM task_assignee WHERE tc_id = %s AND user_id = %s", (tc_id, user_id)
    ).fetchone()
    if not ok:
        raise ApiError(403, "NOT_ASSIGNED", "您不是该文书的分配标注员。")


def get_prop_draft(conn: Connection, tc_id: int, user: dict) -> dict[str, Any]:
    ctx = _load_tc_context(conn, tc_id)
    _assert_assigned(conn, tc_id, user["user_id"])
    ap = conn.execute(
        "SELECT * FROM annotation_prop WHERE tc_id = %s AND annotator_id = %s",
        (tc_id, user["user_id"]),
    ).fetchone()
    if ap is None:
        ap = conn.execute(
            "INSERT INTO annotation_prop (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) RETURNING *",
            (tc_id, user["user_id"]),
        ).fetchone()
    _, _, labels_dict, rel_types_dict = load_guide_defs(conn, ctx["guide_version_id"])
    items = load_prop_items(conn, "annotation_prop_item", ap["ap_id"], labels_dict)
    return {
        "task_case": ctx,
        "annotation": dict(ap),
        "items": items,
        "labels": labels_dict,
        "rel_types": rel_types_dict,
        "readonly": not (ctx["stage"] == "PROP_ANNOTATING" and ap["status"] == "DRAFT"),
    }


def apply_prop_ops(
    conn: Connection,
    table: str,
    fk_val: int,
    reasoning_text: str,
    labels_by_id: dict,
    labels_dict: list[dict],
    ops: list[dict[str, Any]],
    has_explain: bool = False,
) -> list[dict]:
    """通用的命题条目增/改/删操作执行器（正式标注、标准样例、学生练习共用）。"""
    fk_col = {
        "annotation_prop_item": "ap_id",
        "std_prop": "std_id",
        "attempt_prop": "attempt_id",
    }[table]
    has_state = table in ("annotation_prop_item", "attempt_prop")
    need_renumber = False

    for op in ops:
        kind_op = str(op.get("op") or "").lower()
        cur_items = load_prop_items(conn, table, fk_val, labels_dict)
        cur_spans = to_span_items(cur_items)

        if kind_op == "create":
            item_kind = str(op.get("item_kind") or "PROP").upper()
            cs, ce = int(op["char_start"]), int(op["char_end"])
            state = str(op.get("state") or "LABELED").upper()
            if not has_state:
                state = "LABELED"
            lid = int(op["label_id"]) if op.get("label_id") is not None else None
            quote = RuleValidator.validate_prop_span(reasoning_text, cs, ce, cur_spans)
            RuleValidator.validate_prop_label(item_kind, state, lid, labels_by_id)
            if state == "PENDING":
                lid = None
            try:
                with conn.transaction():
                    if has_state:
                        conn.execute(
                            f"""
                            INSERT INTO {table} ({fk_col}, item_kind, seq_no, char_start, char_end, quote, label_id, state)
                            VALUES (%s,%s,NULL,%s,%s,%s,%s,%s)
                            """,
                            (fk_val, item_kind, cs, ce, quote, lid, state),
                        )
                    else:
                        conn.execute(
                            f"""
                            INSERT INTO {table} ({fk_col}, item_kind, seq_no, char_start, char_end, quote, label_id, explain)
                            VALUES (%s,%s,NULL,%s,%s,%s,%s,%s)
                            """,
                            (fk_val, item_kind, cs, ce, quote, lid, str(op.get("explain") or "")),
                        )
            except ExclusionViolation:
                raise ApiError(422, "OVERLAP", "选区与已有标注片段重叠，请重新划定范围。")
            if item_kind == "PROP":
                need_renumber = True

        elif kind_op in ("set_label", "update"):
            iid = int(op["item_id"])
            target = next((x for x in cur_items if x["item_id"] == iid), None)
            if target is None:
                raise ApiError(404, "ITEM_NOT_FOUND", "要修改的条目不存在。")
            item_kind = str(op.get("item_kind") or target["item_kind"]).upper()
            state = str(op.get("state") or target.get("state", "LABELED")).upper()
            if not has_state:
                state = "LABELED"
            lid = int(op["label_id"]) if op.get("label_id") is not None else None
            if state == "PENDING":
                lid = None
            elif "label_id" not in op and lid is None:
                lid = target["label_id"]
            RuleValidator.validate_prop_label(item_kind, state, lid, labels_by_id)
            if item_kind != target["item_kind"]:
                need_renumber = True
            if has_state:
                conn.execute(
                    f"UPDATE {table} SET item_kind = %s, seq_no = CASE WHEN %s='NON_ARG' THEN NULL ELSE seq_no END, label_id = %s, state = %s WHERE item_id = %s AND {fk_col} = %s",
                    (item_kind, item_kind, lid, state, iid, fk_val),
                )
            else:
                explain = op.get("explain", target.get("explain", ""))
                conn.execute(
                    f"UPDATE {table} SET item_kind = %s, seq_no = CASE WHEN %s='NON_ARG' THEN NULL ELSE seq_no END, label_id = %s, explain = %s WHERE item_id = %s AND {fk_col} = %s",
                    (item_kind, item_kind, lid, str(explain or ""), iid, fk_val),
                )

        elif kind_op == "delete":
            iid = int(op["item_id"])
            target = next((x for x in cur_items if x["item_id"] == iid), None)
            if target is None:
                continue
            conn.execute(f"DELETE FROM {table} WHERE item_id = %s AND {fk_col} = %s", (iid, fk_val))
            if target["item_kind"] == "PROP":
                need_renumber = True
        else:
            raise ApiError(400, "VALIDATION_FAILED", f"不支持的操作类型：{kind_op}")

    if need_renumber:
        renumber_props(conn, table, fk_val)
    return load_prop_items(conn, table, fk_val, labels_dict)


def patch_prop(
    conn: Connection, tc_id: int, user: dict, data: dict[str, Any], client_op_id: str | None = None
) -> dict[str, Any]:
    ctx = _load_tc_context(conn, tc_id)
    _assert_assigned(conn, tc_id, user["user_id"])
    ap = conn.execute(
        "SELECT * FROM annotation_prop WHERE tc_id = %s AND annotator_id = %s FOR UPDATE",
        (tc_id, user["user_id"]),
    ).fetchone()
    if ap is None:
        ap = conn.execute(
            "INSERT INTO annotation_prop (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) RETURNING *",
            (tc_id, user["user_id"]),
        ).fetchone()
    if ctx["stage"] != "PROP_ANNOTATING" or ap["status"] != "DRAFT":
        raise ApiError(409, "STAGE_LOCKED", "该文书命题标注已锁定，不能继续修改。")

    labels_by_id, _, labels_dict, _ = load_guide_defs(conn, ctx["guide_version_id"])
    if client_op_id and not record_client_op(conn, "PROP", ap["ap_id"], client_op_id):
        return {"version": ap["version"], "items": load_prop_items(conn, "annotation_prop_item", ap["ap_id"], labels_dict), "dedup": True}

    expected_ver = data.get("version")
    if expected_ver is not None and int(expected_ver) != int(ap["version"]):
        raise ApiError(
            409,
            "STALE_VERSION",
            "检测到其他标签页已更新草稿，请刷新后再试。",
            details={"server_version": ap["version"]},
        )

    ops = list(data.get("ops") or [])
    items = apply_prop_ops(conn, "annotation_prop_item", ap["ap_id"], ctx["reasoning_text"], labels_by_id, labels_dict, ops)
    new_ver = int(ap["version"]) + 1
    conn.execute("UPDATE annotation_prop SET version = %s, updated_at = now() WHERE ap_id = %s", (new_ver, ap["ap_id"]))
    return {"version": new_ver, "items": items}


def submit_prop(conn: Connection, tc_id: int, user: dict, version: int, ip_addr: str = "") -> tuple[int, dict[str, Any]]:
    """严格委托给设计文档 v1.1 第 4 章的 PropSubmissionServiceImpl。"""
    # 若该标注员尚未拉取草稿行，先确认是否在分配名单中并补齐空草稿（保持 PropSubmissionServiceImpl 语义纯洁）
    assigned = conn.execute("SELECT 1 FROM task_assignee WHERE tc_id = %s AND user_id = %s", (tc_id, user["user_id"])).fetchone()
    if assigned:
        conn.execute(
            "INSERT INTO annotation_prop (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) ON CONFLICT DO NOTHING",
            (tc_id, user["user_id"]),
        )
    svc = PropSubmissionServiceImpl(
        uow=PgUnitOfWork(conn),
        tc_repo=TaskCaseRepoImpl(conn),
        pa_repo=PropAnnotationRepoImpl(conn),
        outbox=OutboxRepoImpl(conn),
        policy=DefaultSubmissionPolicy(),
    )
    res = svc.submit_prop(user["user_id"], tc_id, int(version), utcnow())

    mapping = {
        SubmitCode.SUBMITTED: 200,
        SubmitCode.STAGE_ADVANCED: 200,
        SubmitCode.ALREADY_SUBMITTED: 409,
        SubmitCode.STALE_VERSION: 409,
        SubmitCode.STAGE_LOCKED: 409,
        SubmitCode.NOT_ASSIGNED: 404,
        SubmitCode.POLICY_REJECTED: 422,
    }
    messages = {
        SubmitCode.SUBMITTED: "命题标注已提交，等待同组其他标注员完成。",
        SubmitCode.STAGE_ADVANCED: "命题标注已提交，全员已完成，文书已自动进入待命题裁定！",
        SubmitCode.ALREADY_SUBMITTED: "您已提交过该文书的命题标注，无需重复提交。",
        SubmitCode.STALE_VERSION: "草稿版本已过期，请刷新页面后重新提交。",
        SubmitCode.STAGE_LOCKED: "文书当前不在命题标注阶段，无法提交。",
        SubmitCode.NOT_ASSIGNED: "文书不存在或未分配给您。",
        SubmitCode.POLICY_REJECTED: "仍有待定性命题未完成标签选择，请全部定性后再提交。" if res.reason == "HAS_PENDING" else "不满足提交完整性要求。",
    }
    status = mapping[res.code]
    body: dict[str, Any] = {
        "code": res.code.value,
        "message": messages[res.code],
        "stage": res.new_stage,
        "submitted_at": res.submitted_at,
        "pending_ids": list(res.pending_ids),
    }
    if status == 200:
        write_audit(conn, user["user_id"], user["active_role"], "SUBMIT_PROP", "task_case", tc_id, {"code": res.code.value, "stage": res.new_stage}, ip_addr)
    return status, body


def apply_rel_ops(
    conn: Connection,
    rel_table: str,
    arg_table: str,
    fk_col: str,
    arg_prop_col: str,
    fk_val: int,
    props_dict: list[dict],
    rel_types_by_code: dict,
    ops: list[dict[str, Any]],
    has_explain: bool = False,
) -> list[dict]:
    """通用的关系增/改类型/删（含级联确认）执行器。"""
    props_only = [p for p in props_dict if p["item_kind"] == "PROP"]
    props_by_id = {s.item_id: s for s in to_span_items(props_only)}
    seq_map = {p["item_id"]: p["seq_no"] for p in props_only}

    for op in ops:
        kind_op = str(op.get("op") or "").lower()
        cur_rels = load_rel_items(conn, rel_table, fk_val, seq_map)
        cur_recs = to_rel_records(cur_rels)

        if kind_op == "create":
            rc = str(op.get("rel_code") or "").strip().upper()
            prems = [int(x) for x in (op.get("premise_prop_ids") or [])]
            tt = str(op.get("target_type") or "PROP").upper()
            tpid = int(op["target_prop_id"]) if op.get("target_prop_id") is not None else None
            trid = int(op["target_rel_id"]) if op.get("target_rel_id") is not None else None
            if tt == "NONE":
                tpid = trid = None
            elif tt == "PROP":
                trid = None
            elif tt == "REL":
                tpid = None
            clean_prems = RuleValidator.validate_relation(
                rc, prems, tt, tpid, trid, props_by_id, cur_recs, rel_types_by_code
            )
            if has_explain:
                row = conn.execute(
                    f"INSERT INTO {rel_table} ({fk_col}, rel_code, target_type, target_prop_id, target_rel_id, explain) VALUES (%s,%s,%s,%s,%s,%s) RETURNING rel_id",
                    (fk_val, rc, tt, tpid, trid, str(op.get("explain") or "")),
                ).fetchone()
            else:
                row = conn.execute(
                    f"INSERT INTO {rel_table} ({fk_col}, rel_code, target_type, target_prop_id, target_rel_id) VALUES (%s,%s,%s,%s,%s) RETURNING rel_id",
                    (fk_val, rc, tt, tpid, trid),
                ).fetchone()
            rid = int(row["rel_id"])
            for pid in clean_prems:
                conn.execute(f"INSERT INTO {arg_table} (rel_id, {arg_prop_col}) VALUES (%s,%s)", (rid, pid))

        elif kind_op in ("update_type", "update"):
            rid = int(op["rel_id"])
            target = next((r for r in cur_rels if r["rel_id"] == rid), None)
            if target is None:
                raise ApiError(404, "ITEM_NOT_FOUND", "关系不存在。")
            rc = str(op.get("rel_code") or target["rel_code"]).strip().upper()
            RuleValidator.validate_relation(
                rc,
                target["premise_prop_ids"],
                target["target_type"],
                target["target_prop_id"],
                target["target_rel_id"],
                props_by_id,
                cur_recs,
                rel_types_by_code,
                ignore_rel_id=rid,
            )
            if has_explain:
                conn.execute(
                    f"UPDATE {rel_table} SET rel_code = %s, explain = %s WHERE rel_id = %s AND {fk_col} = %s",
                    (rc, str(op.get("explain", target.get("explain", "")) or ""), rid, fk_val),
                )
            else:
                conn.execute(
                    f"UPDATE {rel_table} SET rel_code = %s WHERE rel_id = %s AND {fk_col} = %s",
                    (rc, rid, fk_val),
                )

        elif kind_op == "delete":
            rid = int(op["rel_id"])
            if not any(r["rel_id"] == rid for r in cur_rels):
                continue
            deps = find_dependent_relations(cur_recs, rid)
            if deps and not op.get("confirm_cascade", False):
                nots = format_notations(cur_recs, seq_map)
                raise ApiError(
                    409,
                    "HAS_DEPENDENTS",
                    f"有 {len(deps)} 条反对关系指向该关系，删除将一并移除这些依赖关系。",
                    details={"dependent_ids": deps, "dependent_notations": [nots.get(d, str(d)) for d in deps]},
                )
            conn.execute(f"DELETE FROM {rel_table} WHERE rel_id = %s AND {fk_col} = %s", (rid, fk_val))
        else:
            raise ApiError(400, "VALIDATION_FAILED", f"不支持的操作类型：{kind_op}")

    return load_rel_items(conn, rel_table, fk_val, seq_map)


def get_rel_draft(conn: Connection, tc_id: int, user: dict) -> dict[str, Any]:
    ctx = _load_tc_context(conn, tc_id)
    _assert_assigned(conn, tc_id, user["user_id"])
    if ctx["stage"] in ("PROP_ANNOTATING", "WAIT_PROP_JUDGE"):
        raise ApiError(409, "PROP_NOT_FINALIZED", "命题尚未定稿，暂不能进入关系标注。")
    ar = conn.execute(
        "SELECT * FROM annotation_rel WHERE tc_id = %s AND annotator_id = %s",
        (tc_id, user["user_id"]),
    ).fetchone()
    if ar is None:
        ar = conn.execute(
            "INSERT INTO annotation_rel (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) RETURNING *",
            (tc_id, user["user_id"]),
        ).fetchone()
    _, _, labels_dict, rel_types_dict = load_guide_defs(conn, ctx["guide_version_id"])
    final_items = load_prop_items(conn, "final_prop", tc_id, labels_dict)
    props_only = [p for p in final_items if p["item_kind"] == "PROP"]
    seq_map = {p["item_id"]: p["seq_no"] for p in props_only}
    rels = load_rel_items(conn, "annotation_rel_item", ar["ar_id"], seq_map)
    layout_row = conn.execute(
        "SELECT positions FROM graph_layout WHERE user_id = %s AND scope_type = 'REL' AND ref_id = %s",
        (user["user_id"], ar["ar_id"]),
    ).fetchone()
    positions = layout_row["positions"] if layout_row else {}
    if not positions and props_only:
        positions = compute_auto_layout([p["item_id"] for p in props_only], to_rel_records(rels), seq_map)
    return {
        "task_case": ctx,
        "annotation": dict(ar),
        "final_items": final_items,
        "props": props_only,
        "rels": rels,
        "rel_types": rel_types_dict,
        "labels": labels_dict,
        "positions": positions,
        "readonly": not (ctx["stage"] == "REL_ANNOTATING" and ar["status"] == "DRAFT"),
    }


def patch_rel(
    conn: Connection, tc_id: int, user: dict, data: dict[str, Any], client_op_id: str | None = None
) -> dict[str, Any]:
    ctx = _load_tc_context(conn, tc_id)
    _assert_assigned(conn, tc_id, user["user_id"])
    ar = conn.execute(
        "SELECT * FROM annotation_rel WHERE tc_id = %s AND annotator_id = %s FOR UPDATE",
        (tc_id, user["user_id"]),
    ).fetchone()
    if ar is None:
        ar = conn.execute(
            "INSERT INTO annotation_rel (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) RETURNING *",
            (tc_id, user["user_id"]),
        ).fetchone()
    if ctx["stage"] != "REL_ANNOTATING" or ar["status"] != "DRAFT":
        raise ApiError(409, "STAGE_LOCKED", "该文书关系标注已锁定，不能修改。")
    _, rel_types_by_code, labels_dict, _ = load_guide_defs(conn, ctx["guide_version_id"])
    final_items = load_prop_items(conn, "final_prop", tc_id, labels_dict)
    seq_map = {p["item_id"]: p["seq_no"] for p in final_items if p["item_kind"] == "PROP"}

    if client_op_id and not record_client_op(conn, "REL", ar["ar_id"], client_op_id):
        return {"version": ar["version"], "rels": load_rel_items(conn, "annotation_rel_item", ar["ar_id"], seq_map), "dedup": True}
    expected_ver = data.get("version")
    if expected_ver is not None and int(expected_ver) != int(ar["version"]):
        raise ApiError(409, "STALE_VERSION", "检测到关系草稿版本已更新，请刷新。", details={"server_version": ar["version"]})

    rels = apply_rel_ops(
        conn, "annotation_rel_item", "annotation_rel_arg", "ar_id", "final_prop_id",
        ar["ar_id"], final_items, rel_types_by_code, list(data.get("ops") or []),
    )
    new_ver = int(ar["version"]) + 1
    conn.execute("UPDATE annotation_rel SET version = %s, updated_at = now() WHERE ar_id = %s", (new_ver, ar["ar_id"]))
    return {"version": new_ver, "rels": rels}


def submit_rel(conn: Connection, tc_id: int, user: dict, version: int, ip_addr: str = "") -> dict[str, Any]:
    tc = conn.execute("SELECT tc_id, stage, judge_id FROM task_case WHERE tc_id = %s FOR UPDATE", (tc_id,)).fetchone()
    if tc is None:
        raise ApiError(404, "NOT_FOUND", "任务文书不存在。")
    assignees = [r["user_id"] for r in conn.execute("SELECT user_id FROM task_assignee WHERE tc_id = %s", (tc_id,)).fetchall()]
    if user["user_id"] not in assignees:
        raise ApiError(404, "NOT_ASSIGNED", "您不是该文书的分配标注员。")
    ar = conn.execute("SELECT * FROM annotation_rel WHERE tc_id = %s AND annotator_id = %s", (tc_id, user["user_id"])).fetchone()
    if ar is None:
        ar = conn.execute("INSERT INTO annotation_rel (tc_id, annotator_id, status, version) VALUES (%s,%s,'DRAFT',1) RETURNING *", (tc_id, user["user_id"])).fetchone()
    if ar["status"] == "SUBMITTED":
        raise ApiError(409, "ALREADY_SUBMITTED", "您已提交过关系标注。")
    if tc["stage"] != "REL_ANNOTATING":
        raise ApiError(409, "STAGE_LOCKED", "文书当前不在关系标注阶段。")
    now = utcnow()
    cur = conn.execute(
        "UPDATE annotation_rel SET status = 'SUBMITTED', version = version + 1, submitted_at = %s, updated_at = %s WHERE ar_id = %s AND version = %s",
        (now, now, ar["ar_id"], int(version)),
    )
    if cur.rowcount != 1:
        raise ApiError(409, "STALE_VERSION", "草稿版本冲突，请刷新后重试。")
    done = int(conn.execute("SELECT COUNT(*) AS c FROM annotation_rel WHERE tc_id = %s AND status = 'SUBMITTED'", (tc_id,)).fetchone()["c"])
    new_stage = tc["stage"]
    code = "SUBMITTED"
    if done >= len(assignees):
        new_stage = "WAIT_REL_JUDGE"
        code = "STAGE_ADVANCED"
        conn.execute("UPDATE task_case SET stage = 'WAIT_REL_JUDGE', version = version + 1 WHERE tc_id = %s", (tc_id,))
        enqueue_outbox(conn, "REL_ALL_SUBMITTED", {"tcId": tc_id, "judgeId": tc["judge_id"]}, dedup_key=f"tc:{tc_id}:rel_done")
    write_audit(conn, user["user_id"], user["active_role"], "SUBMIT_REL", "task_case", tc_id, {"stage": new_stage}, ip_addr)
    return {
        "code": code,
        "message": "关系标注已提交，全员已完成，已进入待关系裁定！" if code == "STAGE_ADVANCED" else "关系标注已提交，等待同组其他标注员完成。",
        "stage": new_stage,
        "submitted_at": now,
    }


def save_layout(conn: Connection, user: dict, scope_type: str, ref_id: int, positions: dict) -> None:
    if scope_type not in ("REL", "ADJ", "FINAL", "STD", "ATTEMPT"):
        raise ApiError(400, "VALIDATION_FAILED", "无效的画布作用域。")
    conn.execute(
        """
        INSERT INTO graph_layout (user_id, scope_type, ref_id, positions, updated_at)
        VALUES (%s, %s, %s, %s, now())
        ON CONFLICT (user_id, scope_type, ref_id) DO UPDATE SET positions = EXCLUDED.positions, updated_at = now()
        """,
        (user["user_id"], scope_type, int(ref_id), Jsonb(positions or {})),
    )


def compute_layout_api(conn: Connection, scope_type: str, ref_id: int) -> dict[str, dict[str, float]]:
    if scope_type == "REL":
        ar = conn.execute("SELECT tc_id FROM annotation_rel WHERE ar_id = %s", (ref_id,)).fetchone()
        if not ar:
            raise ApiError(404, "NOT_FOUND", "关系标注不存在。")
        props = conn.execute("SELECT item_id, seq_no FROM final_prop WHERE tc_id = %s AND item_kind = 'PROP' ORDER BY seq_no", (ar["tc_id"],)).fetchall()
        seq_map = {p["item_id"]: p["seq_no"] for p in props}
        rels = load_rel_items(conn, "annotation_rel_item", ref_id, seq_map)
    elif scope_type == "FINAL":
        props = conn.execute("SELECT item_id, seq_no FROM final_prop WHERE tc_id = %s AND item_kind = 'PROP' ORDER BY seq_no", (ref_id,)).fetchall()
        seq_map = {p["item_id"]: p["seq_no"] for p in props}
        rels = load_rel_items(conn, "final_rel", ref_id, seq_map)
    elif scope_type == "STD":
        props = conn.execute("SELECT item_id, seq_no FROM std_prop WHERE std_id = %s AND item_kind = 'PROP' ORDER BY seq_no", (ref_id,)).fetchall()
        seq_map = {p["item_id"]: p["seq_no"] for p in props}
        rels = load_rel_items(conn, "std_rel", ref_id, seq_map)
    elif scope_type == "ATTEMPT":
        att = conn.execute("SELECT std_id FROM attempt WHERE attempt_id = %s", (ref_id,)).fetchone()
        if not att:
            raise ApiError(404, "NOT_FOUND", "作答不存在。")
        props = conn.execute("SELECT item_id, seq_no FROM std_prop WHERE std_id = %s AND item_kind = 'PROP' ORDER BY seq_no", (att["std_id"],)).fetchall()
        seq_map = {p["item_id"]: p["seq_no"] for p in props}
        rels = load_rel_items(conn, "attempt_rel", ref_id, seq_map)
    else:
        raise ApiError(400, "VALIDATION_FAILED", "不支持自动布局的作用域。")
    return compute_auto_layout([p["item_id"] for p in props], to_rel_records(rels), seq_map)


def search_labels(conn: Connection, version_id: int, q: str) -> list[dict]:
    _, _, labels, _ = load_guide_defs(conn, version_id)
    kw = (q or "").strip().lower()
    if not kw:
        return labels
    return [
        lb for lb in labels
        if kw in lb["code"].lower() or kw in lb["name"].lower()
        or kw in (lb.get("definition") or "").lower() or kw in (lb.get("markers") or "").lower()
    ]


def post_rel_message(conn: Connection, tc_id: int, user: dict, content: str) -> dict[str, Any]:
    txt = (content or "").strip()
    if not txt:
        raise ApiError(400, "VALIDATION_FAILED", "留言内容不能为空。")
    ctx = _load_tc_context(conn, tc_id)
    row = conn.execute(
        """
        INSERT INTO feedback_message (msg_type, ref_id, sender_id, receiver_id, content)
        VALUES ('REL_MSG', %s, %s, %s, %s) RETURNING *
        """,
        (tc_id, user["user_id"], ctx["judge_id"], txt),
    ).fetchone()
    if ctx["judge_id"]:
        enqueue_outbox(conn, "FEEDBACK", {"msgId": row["msg_id"], "userId": ctx["judge_id"], "title": f"收到关系标注留言（{ctx['case_no']}）", "content": txt, "link": f"#adjudicate-rel/{tc_id}"})
    return dict(row)
