"""提交完整性与阶段收敛策略（ADR-02 信息隐藏核心）。"""
from __future__ import annotations

from app.domain.model import PolicyCheck, PropItemPO


class DefaultSubmissionPolicy:
    """默认规则：无待定性命题即可提交；全部分配标注员均提交后推进至 WAIT_PROP_JUDGE。"""

    def can_submit(self, items: list[PropItemPO]) -> PolicyCheck:
        pending = tuple(
            it.item_id for it in items if it.item_kind == "PROP" and it.state == "PENDING"
        )
        if pending:
            return PolicyCheck(allowed=False, reason="HAS_PENDING", pending_ids=pending)
        return PolicyCheck(allowed=True)

    def should_advance(self, submitted_count: int, total_assignees: int) -> bool:
        return submitted_count >= total_assignees


class QuorumSubmissionPolicy:
    """变更示例规则：至少标注 min_props 条已定性命题；达到 min_count 人即可提前进入裁定。"""

    def __init__(self, min_props: int = 1, min_count: int = 2) -> None:
        self._min_props = min_props
        self._min_count = min_count

    def can_submit(self, items: list[PropItemPO]) -> PolicyCheck:
        pending = tuple(
            it.item_id for it in items if it.item_kind == "PROP" and it.state == "PENDING"
        )
        if pending:
            return PolicyCheck(allowed=False, reason="HAS_PENDING", pending_ids=pending)
        labeled = sum(1 for it in items if it.item_kind == "PROP" and it.state == "LABELED")
        if labeled < self._min_props:
            return PolicyCheck(allowed=False, reason="TOO_FEW_PROPS")
        return PolicyCheck(allowed=True)

    def should_advance(self, submitted_count: int, total_assignees: int) -> bool:
        return submitted_count >= min(self._min_count, total_assignees)
