"""PostgreSQL 仓储实现（实现 app.domain.ports 中的核心接口，对齐设计文档第 4 章）。"""
from __future__ import annotations

from datetime import datetime

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.domain.model import PropAnnotationPO, PropItemPO, TaskCasePO


class TaskCaseRepoImpl:
    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def lock_for_update(self, tc_id: int) -> TaskCasePO | None:
        row = self._conn.execute(
            "SELECT tc_id, stage, judge_id FROM task_case WHERE tc_id = %s FOR UPDATE",
            (tc_id,),
        ).fetchone()
        if row is None:
            return None
        assignees = self._conn.execute(
            "SELECT user_id FROM task_assignee WHERE tc_id = %s ORDER BY user_id",
            (tc_id,),
        ).fetchall()
        return TaskCasePO(
            tc_id=row["tc_id"],
            stage=row["stage"],
            assignee_ids=tuple(r["user_id"] for r in assignees),
            judge_id=row["judge_id"],
        )

    def update_stage(self, tc_id: int, next_stage: str) -> None:
        self._conn.execute(
            "UPDATE task_case SET stage = %s, version = version + 1 WHERE tc_id = %s",
            (next_stage, tc_id),
        )


class PropAnnotationRepoImpl:
    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def find_by_owner(self, tc_id: int, annotator_id: int) -> PropAnnotationPO | None:
        row = self._conn.execute(
            """
            SELECT ap_id, tc_id, annotator_id, status, version, submitted_at
              FROM annotation_prop
             WHERE tc_id = %s AND annotator_id = %s
            """,
            (tc_id, annotator_id),
        ).fetchone()
        if row is None:
            return None
        return PropAnnotationPO(**row)

    def list_items(self, ap_id: int) -> list[PropItemPO]:
        rows = self._conn.execute(
            "SELECT item_id, item_kind, state FROM annotation_prop_item WHERE ap_id = %s ORDER BY char_start",
            (ap_id,),
        ).fetchall()
        return [PropItemPO(**r) for r in rows]

    def mark_submitted(self, ap_id: int, expected_ver: int, now: datetime) -> bool:
        cur = self._conn.execute(
            """
            UPDATE annotation_prop
               SET status = 'SUBMITTED', version = version + 1, submitted_at = %s, updated_at = %s
             WHERE ap_id = %s AND status = 'DRAFT' AND version = %s
            """,
            (now, now, ap_id, expected_ver),
        )
        return cur.rowcount == 1

    def count_submitted(self, tc_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM annotation_prop WHERE tc_id = %s AND status = 'SUBMITTED'",
            (tc_id,),
        ).fetchone()
        return int(row["cnt"])


class OutboxRepoImpl:
    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def enqueue(self, event_type: str, dedup_key: str, payload: dict, now: datetime) -> None:
        self._conn.execute(
            """
            INSERT INTO outbox_event (event_type, dedup_key, payload, status, created_at)
            VALUES (%s, %s, %s, 'PENDING', %s)
            ON CONFLICT (dedup_key) WHERE dedup_key IS NOT NULL DO NOTHING
            """,
            (event_type, dedup_key, Jsonb(payload), now),
        )
