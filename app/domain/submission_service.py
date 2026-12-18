"""核心用例控制器：提交命题标注与阶段收敛（UC06，对齐设计文档 v1.1 第 4 章）。"""
from __future__ import annotations

from datetime import datetime

from app.domain.model import SubmitCode, SubmitResultVO
from app.domain.ports import (
    OutboxRepo,
    PropAnnotationRepo,
    SubmissionPolicy,
    TaskCaseRepo,
    UnitOfWork,
)


class PropSubmissionServiceImpl:
    def __init__(
        self,
        uow: UnitOfWork,
        tc_repo: TaskCaseRepo,
        pa_repo: PropAnnotationRepo,
        outbox: OutboxRepo,
        policy: SubmissionPolicy,
    ) -> None:
        self._uow = uow
        self._tc_repo = tc_repo
        self._pa_repo = pa_repo
        self._outbox = outbox
        self._policy = policy

    def submit_prop(
        self, annotator_id: int, tc_id: int, version: int, now: datetime
    ) -> SubmitResultVO:
        with self._uow:
            tc = self._tc_repo.lock_for_update(tc_id)
            if tc is None or annotator_id not in tc.assignee_ids:
                return SubmitResultVO(code=SubmitCode.NOT_ASSIGNED)

            pa = self._pa_repo.find_by_owner(tc_id, annotator_id)
            if pa is None:
                return SubmitResultVO(code=SubmitCode.NOT_ASSIGNED)
            if pa.status == "SUBMITTED":
                return SubmitResultVO(
                    code=SubmitCode.ALREADY_SUBMITTED,
                    new_stage=tc.stage,
                    submitted_at=pa.submitted_at,
                )
            if tc.stage != "PROP_ANNOTATING":
                return SubmitResultVO(code=SubmitCode.STAGE_LOCKED, new_stage=tc.stage)

            check = self._policy.can_submit(self._pa_repo.list_items(pa.ap_id))
            if not check.allowed:
                return SubmitResultVO(
                    code=SubmitCode.POLICY_REJECTED,
                    reason=check.reason,
                    pending_ids=check.pending_ids,
                )

            if not self._pa_repo.mark_submitted(pa.ap_id, version, now):
                return SubmitResultVO(code=SubmitCode.STALE_VERSION)

            done_cnt = self._pa_repo.count_submitted(tc_id)
            if self._policy.should_advance(done_cnt, len(tc.assignee_ids)):
                self._tc_repo.update_stage(tc_id, "WAIT_PROP_JUDGE")
                self._outbox.enqueue(
                    "PROP_ALL_SUBMITTED",
                    f"tc:{tc_id}:prop_done",
                    {"tcId": tc_id, "judgeId": tc.judge_id},
                    now,
                )
                return SubmitResultVO(
                    code=SubmitCode.STAGE_ADVANCED,
                    new_stage="WAIT_PROP_JUDGE",
                    submitted_at=now,
                )

            return SubmitResultVO(
                code=SubmitCode.SUBMITTED,
                new_stage=tc.stage,
                submitted_at=now,
            )
