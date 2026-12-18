"""任务均匀自动分配算法（Task.Create.Auto：各标注员文书数极差 ≤ 1）。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AssignPlanItem:
    case_id: int
    annotator_ids: tuple[int, ...]
    judge_id: int
    same_role_warning: bool


def auto_assign(
    case_ids: list[int],
    annotator_ids: list[int],
    judge_ids: list[int],
    per_case: int = 2,
) -> list[AssignPlanItem]:
    if per_case < 1 or per_case > 5:
        raise ValueError("每份文书的标注人数必须在 1～5 人之间。")
    if len(annotator_ids) < per_case:
        raise ValueError(f"可选标注员人数（{len(annotator_ids)}）少于每份文书所需人数（{per_case}）。")
    if not judge_ids:
        raise ValueError("至少需要选择 1 名裁定者。")

    ann_load = {uid: 0 for uid in annotator_ids}
    ann_order = {uid: i for i, uid in enumerate(annotator_ids)}
    j_load = {uid: 0 for uid in judge_ids}
    j_order = {uid: i for i, uid in enumerate(judge_ids)}

    plan: list[AssignPlanItem] = []
    for cid in case_ids:
        picked = sorted(annotator_ids, key=lambda u: (ann_load[u], ann_order[u]))[:per_case]
        for u in picked:
            ann_load[u] += 1
        picked_set = set(picked)
        # 优先挑选非本案标注员且负载最低的裁定者，避免无谓的同人兼任告警
        judge = sorted(judge_ids, key=lambda u: (u in picked_set, j_load[u], j_order[u]))[0]
        j_load[judge] += 1
        plan.append(
            AssignPlanItem(
                case_id=cid,
                annotator_ids=tuple(picked),
                judge_id=judge,
                same_role_warning=(judge in picked_set),
            )
        )
    return plan
