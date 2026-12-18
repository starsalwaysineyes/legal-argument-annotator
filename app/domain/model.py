"""领域层不可变数据对象（PO / VO / Enum），与设计文档 v1.1 第 4 章逐字一致。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class SubmitCode(Enum):
    SUBMITTED = "SUBMITTED"                  # 200：本份已交，文书仍在 PROP_ANNOTATING
    STAGE_ADVANCED = "STAGE_ADVANCED"        # 200：本份已交，且已推进至 WAIT_PROP_JUDGE
    ALREADY_SUBMITTED = "ALREADY_SUBMITTED"  # 409：幂等重复提交
    STALE_VERSION = "STALE_VERSION"          # 409：乐观锁版本冲突
    STAGE_LOCKED = "STAGE_LOCKED"            # 409：文书不在 PROP_ANNOTATING 阶段
    NOT_ASSIGNED = "NOT_ASSIGNED"            # 404：文书不存在或非本人分配
    POLICY_REJECTED = "POLICY_REJECTED"      # 422：违反 SubmissionPolicy


@dataclass(frozen=True)
class TaskCasePO:
    tc_id: int
    stage: str
    assignee_ids: tuple[int, ...]
    judge_id: int | None


@dataclass(frozen=True)
class PropAnnotationPO:
    ap_id: int
    tc_id: int
    annotator_id: int
    status: str                              # DRAFT / SUBMITTED
    version: int
    submitted_at: datetime | None


@dataclass(frozen=True)
class PropItemPO:
    item_id: int
    item_kind: str                           # PROP / NON_ARG
    state: str                               # LABELED / PENDING


@dataclass(frozen=True)
class PolicyCheck:
    allowed: bool
    reason: str = ""
    pending_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class SubmitResultVO:
    code: SubmitCode
    new_stage: str | None = None
    submitted_at: datetime | None = None
    reason: str = ""
    pending_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: dict


@dataclass(frozen=True)
class SpanItem:
    item_id: int
    item_kind: str                           # PROP / NON_ARG
    char_start: int
    char_end: int
    label_id: int | None
    label_code: str = ""
    label_name: str = ""
    root_code: str = ""                      # SF / GF / SM / GM / NA
    seq_no: int | None = None
    state: str = "LABELED"
    quote: str = ""
    explain: str = ""


@dataclass(frozen=True)
class LabelDef:
    label_id: int
    category: str                            # PROP / NON_ARG
    code: str
    name: str
    level: int
    parent_id: int | None
    is_leaf: bool
    root_code: str                           # SF / GF / SM / GM / NA


@dataclass(frozen=True)
class RelTypeDef:
    code: str
    name: str
    min_premises: int
    max_premises: int | None
    require_mixed_level: bool
    can_target_rel: bool
    is_directed: bool
    glyph_type: str


@dataclass(frozen=True)
class RelRecord:
    rel_id: int
    rel_code: str
    premise_prop_ids: tuple[int, ...]
    target_type: str                         # PROP / REL / NONE
    target_prop_id: int | None = None
    target_rel_id: int | None = None
    explain: str = ""


@dataclass(frozen=True)
class MasteryResult:
    window_cnt: int
    window_correct_cnt: int
    total_cnt: int
    master_rate: float | None
    level: str                               # INSUFFICIENT / WEAK / FAIR / MASTERED
