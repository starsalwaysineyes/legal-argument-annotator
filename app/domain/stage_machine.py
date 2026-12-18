"""核心实体状态机（IC7 / Task.Flow：任务文书严格单向推进，不可回退）。"""
from __future__ import annotations

TASK_CASE_ORDER = (
    "PROP_ANNOTATING",
    "WAIT_PROP_JUDGE",
    "REL_ANNOTATING",
    "WAIT_REL_JUDGE",
    "COMPLETED",
)

TASK_CASE_NEXT = {
    "PROP_ANNOTATING": "WAIT_PROP_JUDGE",
    "WAIT_PROP_JUDGE": "REL_ANNOTATING",
    "REL_ANNOTATING": "WAIT_REL_JUDGE",
    "WAIT_REL_JUDGE": "COMPLETED",
}

GUIDE_TRANSITIONS = {
    "DRAFT": {"PUBLISHED"},
    "PUBLISHED": {"CURRENT", "DISABLED"},
    "CURRENT": {"PUBLISHED"},
    "DISABLED": {"PUBLISHED"},
}

EXERCISE_TRANSITIONS = {
    "DRAFT": {"PUBLISHED"},
    "PUBLISHED": {"CLOSED"},
    "CLOSED": set(),
}

STD_TRANSITIONS = {
    "DRAFT": {"PUBLISHED"},
    "PUBLISHED": {"OFF"},
    "OFF": {"PUBLISHED"},
}


class StageError(ValueError):
    pass


class StageMachine:
    @staticmethod
    def next_task_case_stage(current: str) -> str:
        nxt = TASK_CASE_NEXT.get(current)
        if nxt is None:
            raise StageError(f"当前阶段 {current} 已是终态，无法继续推进。")
        return nxt

    @staticmethod
    def assert_task_case_stage(current: str, expected: str) -> None:
        if current != expected:
            raise StageError(f"当前阶段为 {current}，不允许执行需要 {expected} 阶段的操作。")

    @staticmethod
    def stage_index(stage: str) -> int:
        return TASK_CASE_ORDER.index(stage)

    @staticmethod
    def can_review_prop(stage: str) -> bool:
        return StageMachine.stage_index(stage) >= StageMachine.stage_index("REL_ANNOTATING")

    @staticmethod
    def can_review_rel(stage: str) -> bool:
        return stage == "COMPLETED"

    @staticmethod
    def can_transition_guide(current: str, target: str) -> bool:
        return target in GUIDE_TRANSITIONS.get(current, set())

    @staticmethod
    def can_transition_exercise(current: str, target: str) -> bool:
        return target in EXERCISE_TRANSITIONS.get(current, set())

    @staticmethod
    def can_transition_std(current: str, target: str) -> bool:
        return target in STD_TRANSITIONS.get(current, set())
