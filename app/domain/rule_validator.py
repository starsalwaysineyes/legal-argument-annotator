"""统一规则校验器（单一事实来源：正式标注、裁定重标、标准样例、学生练习四处共用）。"""
from __future__ import annotations

import re

from app.domain.model import LabelDef, RelRecord, RelTypeDef, SpanItem
from app.domain.notation import canonical_keys

_BLANK_OR_PUNCT_RE = re.compile(
    r"^[\s\u3000，。！？；：、‘’“”（）()【】\[\]《》<>—…\-·,.!?;:\"'`~]+$"
)


class ValidationError(ValueError):
    def __init__(self, code: str, message: str, details: list | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or []


class RuleValidator:
    @staticmethod
    def validate_prop_span(
        reasoning_text: str,
        char_start: int,
        char_end: int,
        existing: list[SpanItem],
        ignore_item_id: int | None = None,
    ) -> str:
        n = len(reasoning_text)
        if not isinstance(char_start, int) or not isinstance(char_end, int):
            raise ValidationError("VALIDATION_FAILED", "起止字符位置必须为整数。")
        if char_start < 0 or char_end > n or char_start >= char_end:
            raise ValidationError("VALIDATION_FAILED", f"字符范围 [{char_start}, {char_end}) 超出裁判理由长度 {n}。")
        quote = reasoning_text[char_start:char_end]
        if not quote or _BLANK_OR_PUNCT_RE.match(quote):
            raise ValidationError("VALIDATION_FAILED", "选中的内容仅包含空白或标点，请重新选择有效文本。")
        for it in existing:
            if ignore_item_id is not None and it.item_id == ignore_item_id:
                continue
            if max(char_start, it.char_end) > min(char_end, it.char_start):
                if char_start < it.char_end and it.char_start < char_end:
                    who = f"{it.seq_no} 号命题" if it.item_kind == "PROP" and it.seq_no else "已有非论证成分"
                    lbl = f"（{it.label_code}）" if it.label_code else ""
                    raise ValidationError("OVERLAP", f"选区与{who}{lbl}重叠，请重新划定范围。")
        return quote

    @staticmethod
    def validate_prop_label(
        item_kind: str,
        state: str,
        label_id: int | None,
        labels_by_id: dict[int, LabelDef],
    ) -> LabelDef | None:
        if item_kind not in ("PROP", "NON_ARG"):
            raise ValidationError("VALIDATION_FAILED", "条目类型仅支持 PROP 或 NON_ARG。")
        if item_kind == "NON_ARG":
            if state == "PENDING" or label_id is None:
                raise ValidationError("VALIDATION_FAILED", "非论证成分必须明确选择具体类型，不支持待定性。")
            ld = labels_by_id.get(label_id)
            if ld is None or ld.category != "NON_ARG":
                raise ValidationError("VALIDATION_FAILED", "所选非论证成分类型不属于当前指南版本。")
            return ld
        if state == "PENDING":
            return None
        if label_id is None:
            raise ValidationError("VALIDATION_FAILED", "已定性命题必须选择标签。")
        ld = labels_by_id.get(label_id)
        if ld is None or ld.category != "PROP":
            raise ValidationError("VALIDATION_FAILED", "所选标签不属于当前指南版本的命题标签。")
        if not ld.is_leaf:
            raise ValidationError("VALIDATION_FAILED", f"标签“{ld.name}”包含下级标签，请继续选择至最细层级（BR5）。")
        return ld

    @staticmethod
    def validate_relation(
        rel_code: str,
        premise_prop_ids: list[int],
        target_type: str,
        target_prop_id: int | None,
        target_rel_id: int | None,
        props_by_id: dict[int, SpanItem],
        existing_rels: list[RelRecord],
        rel_types_by_code: dict[str, RelTypeDef],
        ignore_rel_id: int | None = None,
    ) -> tuple[int, ...]:
        rt = rel_types_by_code.get(rel_code)
        if rt is None:
            raise ValidationError("VALIDATION_FAILED", f"关系类型 {rel_code} 不属于当前指南版本（BR1）。")

        if not premise_prop_ids:
            raise ValidationError("VALIDATION_FAILED", "关系至少需要选择 1 个前提命题。")
        # 去重保持顺序
        unique_premises: list[int] = []
        seen = set()
        for pid in premise_prop_ids:
            if pid not in seen:
                seen.add(pid)
                unique_premises.append(pid)

        for pid in unique_premises:
            sp = props_by_id.get(pid)
            if sp is None or sp.item_kind != "PROP":
                raise ValidationError("VALIDATION_FAILED", "关系只能引用已定稿的命题，不能引用非论证成分（BR4、BR8）。")

        if len(unique_premises) < rt.min_premises:
            raise ValidationError("VALIDATION_FAILED", f"{rt.name}（{rt.code}）至少需要包含 {rt.min_premises} 个命题（BR9）。")
        if rt.max_premises is not None and len(unique_premises) > rt.max_premises:
            raise ValidationError("VALIDATION_FAILED", f"{rt.name}（{rt.code}）最多包含 {rt.max_premises} 个前提命题。")

        # 方向与结论校验
        if not rt.is_directed:
            if target_type != "NONE" or target_prop_id is not None or target_rel_id is not None:
                raise ValidationError("VALIDATION_FAILED", f"{rt.name}（{rt.code}）为无向关系，不应设置结论。")
        else:
            if target_type == "PROP":
                if target_prop_id is None or target_prop_id not in props_by_id or props_by_id[target_prop_id].item_kind != "PROP":
                    raise ValidationError("VALIDATION_FAILED", "结论命题不存在或为非论证成分。")
                if target_prop_id in unique_premises:
                    raise ValidationError("VALIDATION_FAILED", "关系的前提和结论不能是同一个命题（Rel.Check.Self）。")
            elif target_type == "REL":
                if not rt.can_target_rel:
                    raise ValidationError("VALIDATION_FAILED", f"{rt.name}（{rt.code}）不能指向另一条关系，仅反对关系支持。")
                if target_rel_id is None:
                    raise ValidationError("VALIDATION_FAILED", "请选择要指向的目标关系。")
                if ignore_rel_id is not None and target_rel_id == ignore_rel_id:
                    raise ValidationError("VALIDATION_FAILED", "关系不能指向自身。")
                if not any(r.rel_id == target_rel_id for r in existing_rels):
                    raise ValidationError("VALIDATION_FAILED", "目标关系不存在或已被删除。")
            else:
                raise ValidationError("VALIDATION_FAILED", f"{rt.name}（{rt.code}）为有向关系，必须指定结论。")

        # 匹配关系前提必须兼含个别判断（SF/SM）与一般判断（GF/GM）（BR9 / Rel.Check.Match）
        if rt.require_mixed_level:
            roots = {props_by_id[pid].root_code for pid in unique_premises}
            has_specific = bool(roots & {"SF", "SM"})
            has_general = bool(roots & {"GF", "GM"})
            if not (has_specific and has_general):
                raise ValidationError(
                    "VALIDATION_FAILED",
                    "匹配关系（M）的前提中必须同时包含个别判断（SF/SM）和一般判断（GF/GM）（Rel.Check.Match）。",
                )

        # 去重检查（Rel.Check.Dup）
        filtered = [r for r in existing_rels if r.rel_id != ignore_rel_id]
        candidate = RelRecord(
            rel_id=-1,
            rel_code=rel_code,
            premise_prop_ids=tuple(unique_premises),
            target_type=target_type,
            target_prop_id=target_prop_id,
            target_rel_id=target_rel_id,
        )
        keys = canonical_keys(filtered + [candidate])
        cand_key = keys[-1]
        for r in filtered:
            if keys[r.rel_id] == cand_key:
                raise ValidationError("DUPLICATE", "已存在类型、前提和结论完全相同的关系（Rel.Check.Dup）。")

        return tuple(unique_premises)
