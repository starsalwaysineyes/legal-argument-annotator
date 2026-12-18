"""UC06 核心用例纵切 10 场景验证（含 20 轮 Barrier 并发），对齐设计文档 v1.1 第 4 章。"""
from __future__ import annotations

import threading
from datetime import datetime, timezone

from app.domain.model import PropAnnotationPO, PropItemPO, SubmitCode, TaskCasePO
from app.domain.policy import DefaultSubmissionPolicy, QuorumSubmissionPolicy
from app.domain.submission_service import PropSubmissionServiceImpl

NOW = datetime(2026, 12, 19, 8, 0, 0, tzinfo=timezone.utc)


class _MemStore:
    def __init__(self):
        self.lock = threading.Lock()
        self.tc: dict[int, TaskCasePO] = {}
        self.pa: dict[tuple[int, int], PropAnnotationPO] = {}
        self.items: dict[int, list[PropItemPO]] = {}
        self.outbox: dict[str, tuple[str, dict]] = {}


class _FakeUoW:
    def __init__(self, st: _MemStore):
        self.st = st
    def __enter__(self):
        self.st.lock.acquire()
        return self
    def __exit__(self, *_):
        self.st.lock.release()


class _FakeTcRepo:
    def __init__(self, st: _MemStore): self.st = st
    def lock_for_update(self, tc_id: int): return self.st.tc.get(tc_id)
    def update_stage(self, tc_id: int, next_stage: str):
        old = self.st.tc[tc_id]
        self.st.tc[tc_id] = TaskCasePO(old.tc_id, next_stage, old.assignee_ids, old.judge_id)


class _FakePaRepo:
    def __init__(self, st: _MemStore): self.st = st
    def find_by_owner(self, tc_id: int, uid: int): return self.st.pa.get((tc_id, uid))
    def list_items(self, ap_id: int): return list(self.st.items.get(ap_id, []))
    def mark_submitted(self, ap_id: int, expected_ver: int, now: datetime) -> bool:
        for k, v in self.st.pa.items():
            if v.ap_id == ap_id:
                if v.status != "DRAFT" or v.version != expected_ver:
                    return False
                self.st.pa[k] = PropAnnotationPO(v.ap_id, v.tc_id, v.annotator_id, "SUBMITTED", v.version + 1, now)
                return True
        return False
    def count_submitted(self, tc_id: int) -> int:
        return sum(1 for v in self.st.pa.values() if v.tc_id == tc_id and v.status == "SUBMITTED")


class _FakeOutbox:
    def __init__(self, st: _MemStore): self.st = st
    def enqueue(self, et: str, dedup: str, payload: dict, _now: datetime):
        self.st.outbox.setdefault(dedup, (et, payload))


def _make(policy=None):
    st = _MemStore()
    st.tc[1] = TaskCasePO(1, "PROP_ANNOTATING", (10, 20), 99)
    st.pa[(1, 10)] = PropAnnotationPO(100, 1, 10, "DRAFT", 1, None)
    st.pa[(1, 20)] = PropAnnotationPO(200, 1, 20, "DRAFT", 1, None)
    st.items[100] = [PropItemPO(1, "PROP", "LABELED")]
    st.items[200] = [PropItemPO(2, "PROP", "LABELED")]
    svc = PropSubmissionServiceImpl(_FakeUoW(st), _FakeTcRepo(st), _FakePaRepo(st), _FakeOutbox(st), policy or DefaultSubmissionPolicy())
    return st, svc


def test_uc06_scenarios():
    # S1: 非最后一人提交
    st, svc = _make()
    r1 = svc.submit_prop(10, 1, 1, NOW)
    assert r1.code == SubmitCode.SUBMITTED and r1.new_stage == "PROP_ANNOTATING" and not st.outbox
    # S2: 最后一人提交 → 推进 + 1 条 outbox
    r2 = svc.submit_prop(20, 1, 1, NOW)
    assert r2.code == SubmitCode.STAGE_ADVANCED and r2.new_stage == "WAIT_PROP_JUDGE" and len(st.outbox) == 1
    # S3: 幂等重复提交
    r3 = svc.submit_prop(10, 1, 1, NOW)
    assert r3.code == SubmitCode.ALREADY_SUBMITTED
    # S4: 乐观锁冲突
    st, svc = _make()
    assert svc.submit_prop(10, 1, 99, NOW).code == SubmitCode.STALE_VERSION
    # S5: 阶段已锁
    st, svc = _make()
    st.tc[1] = TaskCasePO(1, "WAIT_PROP_JUDGE", (10, 20), 99)
    assert svc.submit_prop(10, 1, 1, NOW).code == SubmitCode.STAGE_LOCKED
    # S6: 未分配人员
    st, svc = _make()
    assert svc.submit_prop(777, 1, 1, NOW).code == SubmitCode.NOT_ASSIGNED
    # S7: 存在 PENDING
    st, svc = _make()
    st.items[100].append(PropItemPO(3, "PROP", "PENDING"))
    rp = svc.submit_prop(10, 1, 1, NOW)
    assert rp.code == SubmitCode.POLICY_REJECTED and rp.pending_ids == (3,)
    # S8: 仅非论证成分在默认策略下允许
    st, svc = _make()
    st.items[100] = [PropItemPO(4, "NON_ARG", "LABELED")]
    assert svc.submit_prop(10, 1, 1, NOW).code == SubmitCode.SUBMITTED
    # S9: QuorumSubmissionPolicy 变更（仅需 2/3 人，且至少 1 条命题）
    st, svc = _make(QuorumSubmissionPolicy(min_props=1, min_count=2))
    st.tc[1] = TaskCasePO(1, "PROP_ANNOTATING", (10, 20, 30), 99)
    st.pa[(1, 30)] = PropAnnotationPO(300, 1, 30, "DRAFT", 1, None)
    st.items[100] = []
    assert svc.submit_prop(10, 1, 1, NOW).code == SubmitCode.POLICY_REJECTED
    st.items[100] = [PropItemPO(1, "PROP", "LABELED")]
    assert svc.submit_prop(10, 1, 1, NOW).code == SubmitCode.SUBMITTED
    assert svc.submit_prop(20, 1, 1, NOW).code == SubmitCode.STAGE_ADVANCED


def test_uc06_20_round_concurrency():
    # S10: 20 轮双人同时撞线，恰好 1 人 STAGE_ADVANCED，outbox 恒为 1
    for _ in range(20):
        st, svc = _make()
        barrier = threading.Barrier(2)
        results = [None, None]
        def worker(idx, uid):
            barrier.wait()
            results[idx] = svc.submit_prop(uid, 1, 1, NOW).code
        t1 = threading.Thread(target=worker, args=(0, 10))
        t2 = threading.Thread(target=worker, args=(1, 20))
        t1.start(); t2.start(); t1.join(); t2.join()
        assert sorted(r.value for r in results) == ["STAGE_ADVANCED", "SUBMITTED"]
        assert len(st.outbox) == 1
