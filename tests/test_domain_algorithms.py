"""纯领域层算法单元测试：RuleValidator、StageMachine、Comparer、Mastery、Assigner、Layout、Notation。"""
from __future__ import annotations

import pytest

from app.domain.assigner import auto_assign
from app.domain.comparer import (
    calc_consistency_rate,
    cluster_prop_candidates,
    compare_propositions,
    compare_relations,
    span_iou,
    strip_edge_punct,
)
from app.domain.layout import compute_auto_layout
from app.domain.mastery import compute_mastery
from app.domain.model import LabelDef, RelRecord, RelTypeDef, SpanItem
from app.domain.notation import canonical_keys, find_dependent_relations, find_relations_referencing_prop, format_notations
from app.domain.rule_validator import RuleValidator, ValidationError
from app.domain.stage_machine import StageError, StageMachine


def _sample_defs():
    labels = {
        1: LabelDef(1, "PROP", "SF", "个别事实", 1, None, True, "SF"),
        2: LabelDef(2, "PROP", "GM", "一般规范", 1, None, False, "GM"),
        3: LabelDef(3, "PROP", "GM-L", "法律条文", 2, 2, True, "GM"),
        4: LabelDef(4, "PROP", "GM-I", "法律解释", 2, 2, True, "GM"),
        5: LabelDef(5, "NON_ARG", "NA-1", "争议焦点", 1, None, True, "NA"),
    }
    rels = {
        "S": RelTypeDef("S", "支持", 1, 1, False, False, True, "SOLID"),
        "A": RelTypeDef("A", "反对", 1, 1, False, True, True, "HOLLOW"),
        "J": RelTypeDef("J", "组合", 2, None, False, False, True, "PLUS"),
        "M": RelTypeDef("M", "匹配", 2, None, True, False, True, "PLUS"),
        "I": RelTypeDef("I", "同一", 2, None, False, False, False, "RECT"),
    }
    return labels, rels


def test_rule_validator_props():
    labels, _ = _sample_defs()
    text = "本院认为，被告构成侵权。"
    existing = [SpanItem(1, "PROP", 5, 11, 1, "SF", "个别事实", "SF", 1, "LABELED", "被告构成侵权")]
    with pytest.raises(ValidationError) as e:
        RuleValidator.validate_prop_span(text, 8, 12, existing)
    assert e.value.code == "OVERLAP"
    with pytest.raises(ValidationError):
        RuleValidator.validate_prop_span(text, 4, 5, [])  # 仅标点
    with pytest.raises(ValidationError):
        RuleValidator.validate_prop_label("PROP", "LABELED", 2, labels)  # 非叶子 GM
    assert RuleValidator.validate_prop_label("PROP", "LABELED", 3, labels).code == "GM-L"
    assert RuleValidator.validate_prop_label("PROP", "PENDING", None, labels) is None
    with pytest.raises(ValidationError):
        RuleValidator.validate_prop_label("NON_ARG", "PENDING", None, labels)


def test_rule_validator_relations():
    _, rels = _sample_defs()
    props = {
        1: SpanItem(1, "PROP", 0, 5, 3, "GM-L", "法条", "GM", 1),
        2: SpanItem(2, "PROP", 6, 10, 1, "SF", "事实", "SF", 2),
        3: SpanItem(3, "PROP", 11, 15, 1, "SF", "结论", "SF", 3),
        4: SpanItem(4, "NON_ARG", 16, 20, 5, "NA-1", "焦点", "NA", None),
    }
    assert RuleValidator.validate_relation("S", [1], "PROP", 2, None, props, [], rels) == (1,)
    # 匹配关系必须兼含个别与一般
    with pytest.raises(ValidationError):
        RuleValidator.validate_relation("M", [2, 3], "PROP", 1, None, props, [], rels)
    assert RuleValidator.validate_relation("M", [1, 2], "PROP", 3, None, props, [], rels) == (1, 2)
    # 禁止引用非论证成分
    with pytest.raises(ValidationError):
        RuleValidator.validate_relation("S", [4], "PROP", 1, None, props, [], rels)
    # 自环
    with pytest.raises(ValidationError):
        RuleValidator.validate_relation("S", [1], "PROP", 1, None, props, [], rels)
    # 重复（无序 J）
    r1 = RelRecord(10, "J", (1, 2), "PROP", 3)
    with pytest.raises(ValidationError) as e:
        RuleValidator.validate_relation("J", [2, 1], "PROP", 3, None, props, [r1], rels)
    assert e.value.code == "DUPLICATE"
    # 反对指向关系允许，支持指向关系禁止
    assert RuleValidator.validate_relation("A", [2], "REL", None, 10, props, [r1], rels) == (2,)
    with pytest.raises(ValidationError):
        RuleValidator.validate_relation("S", [2], "REL", None, 10, props, [r1], rels)


def test_notation_and_dependents():
    r1 = RelRecord(1, "S", (101,), "PROP", 102)
    r2 = RelRecord(2, "A", (103,), "REL", None, 1)
    r3 = RelRecord(3, "A", (104,), "REL", None, 2)
    r4 = RelRecord(4, "J", (102, 101), "PROP", 103)
    r5 = RelRecord(5, "I", (104, 102), "NONE")
    seq = {101: 1, 102: 2, 103: 3, 104: 4}
    nots = format_notations([r3, r1, r2, r4, r5], seq)
    assert nots[1] == "S(1,2)"
    assert nots[2] == "A(3,S(1,2))"
    assert nots[3] == "A(4,A(3,S(1,2)))"
    assert nots[4] == "J(1,2)→3"
    assert nots[5] == "I(2,4)"
    assert find_dependent_relations([r1, r2, r3], 1) == [2, 3]
    assert 3 in find_relations_referencing_prop([r1, r2, r3], 101)


def test_comparer_props_and_rels():
    assert calc_consistency_rate(0, 0, 0) is None
    assert calc_consistency_rate(8, 10, 2) == 66.67
    text = "，被告侵权。原告胜诉。"
    assert strip_edge_punct(text, 0, 6) == (1, 5)
    base = [
        SpanItem(1, "PROP", 1, 5, 1, "SF", "个别事实", "SF", 1, quote="被告侵权"),
        SpanItem(2, "PROP", 6, 10, 3, "GM-L", "法条", "GM", 2, quote="原告胜诉"),
    ]
    mine = [
        SpanItem(11, "PROP", 0, 6, 1, "SF", "个别事实", "SF", 1, quote="，被告侵权。"),  # 仅差两端标点
        SpanItem(12, "PROP", 6, 10, 4, "GM-I", "解释", "GM", 2, quote="原告胜诉"),
    ]
    rows, rate, st = compare_propositions(text, mine, base)
    assert st["hit"] == 1 and st["label_diff"] == 1 and rate == 50.0

    # 嵌套关系比对 + 类型错
    seq = {1: 1, 2: 2, 3: 3}
    br = [RelRecord(1, "S", (1,), "PROP", 2), RelRecord(2, "A", (3,), "REL", None, 1)]
    mr = [RelRecord(11, "S", (1,), "PROP", 2), RelRecord(12, "A", (3,), "REL", None, 11)]
    _, r_rate, r_st = compare_relations(mr, br, seq)
    assert r_rate == 100.0 and r_st["hit"] == 2


def test_cluster_mastery_assigner_layout_stage():
    s1 = SpanItem(1, "PROP", 0, 10, 1, "SF", "", "SF", 1)
    s2 = SpanItem(2, "PROP", 0, 10, 1, "SF", "", "SF", 1)
    cl = cluster_prop_candidates({1: [s1], 2: [s2]})
    assert len(cl) == 1 and cl[0]["unanimous"] is True

    m_ins = compute_mastery([True, False], 2)
    assert m_ins.level == "INSUFFICIENT" and m_ins.master_rate is None
    m_ok = compute_mastery([True] * 8 + [False] * 2 + [False] * 5, 15)
    assert m_ok.level == "MASTERED" and m_ok.master_rate == 80.0 and m_ok.window_cnt == 10

    plan = auto_assign(list(range(1, 11)), [1, 2, 3], [10, 11], per_case=2)
    counts = {1: 0, 2: 0, 3: 0}
    for p in plan:
        for u in p.annotator_ids:
            counts[u] += 1
        assert not p.same_role_warning
    assert max(counts.values()) - min(counts.values()) <= 1

    # 含环路与多分量布局不崩溃
    rels = [RelRecord(1, "S", (1,), "PROP", 2), RelRecord(2, "S", (2,), "PROP", 1)]
    pos = compute_auto_layout([1, 2, 3], rels, {1: 1, 2: 2, 3: 3})
    assert set(pos.keys()) == {"1", "2", "3"}

    assert StageMachine.next_task_case_stage("PROP_ANNOTATING") == "WAIT_PROP_JUDGE"
    with pytest.raises(StageError):
        StageMachine.next_task_case_stage("COMPLETED")
