"""领域层抽象端口（Protocol，DIP：infra/repo 实现这些接口）。"""
from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.domain.model import (
    PolicyCheck,
    PropAnnotationPO,
    PropItemPO,
    SubmitResultVO,
    TaskCasePO,
)


class PropSubmissionService(Protocol):
    def submit_prop(
        self, annotator_id: int, tc_id: int, version: int, now: datetime
    ) -> SubmitResultVO: ...


class SubmissionPolicy(Protocol):
    def can_submit(self, items: list[PropItemPO]) -> PolicyCheck: ...
    def should_advance(self, submitted_count: int, total_assignees: int) -> bool: ...


class TaskCaseRepo(Protocol):
    def lock_for_update(self, tc_id: int) -> TaskCasePO | None: ...
    def update_stage(self, tc_id: int, next_stage: str) -> None: ...


class PropAnnotationRepo(Protocol):
    def find_by_owner(self, tc_id: int, annotator_id: int) -> PropAnnotationPO | None: ...
    def list_items(self, ap_id: int) -> list[PropItemPO]: ...
    def mark_submitted(self, ap_id: int, expected_ver: int, now: datetime) -> bool: ...
    def count_submitted(self, tc_id: int) -> int: ...


class OutboxRepo(Protocol):
    def enqueue(self, event_type: str, dedup_key: str, payload: dict, now: datetime) -> None: ...


class UnitOfWork(Protocol):
    def __enter__(self) -> UnitOfWork: ...
    def __exit__(self, exc_type, exc, tb) -> None: ...
