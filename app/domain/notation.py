"""关系规范键、形式化符号渲染与递归依赖查询（DR15、BR9、Rel.Edit）。"""
from __future__ import annotations

from collections import deque
from typing import Any

from app.domain.model import RelRecord

UNORDERED_TYPES = {"J", "M", "I"}


def topological_order(rels: list[RelRecord]) -> list[RelRecord]:
    """按被引用关系优先的拓扑序排列关系列表（遇环则追加剩余）。"""
    by_id = {r.rel_id: r for r in rels}
    indeg = {r.rel_id: 0 for r in rels}
    children: dict[int, list[int]] = {r.rel_id: [] for r in rels}
    for r in rels:
        if r.target_type == "REL" and r.target_rel_id in by_id:
            children[r.target_rel_id].append(r.rel_id)
            indeg[r.rel_id] += 1
    q = deque(sorted(rid for rid, d in indeg.items() if d == 0))
    ordered: list[RelRecord] = []
    while q:
        rid = q.popleft()
        ordered.append(by_id[rid])
        for ch in sorted(children[rid]):
            indeg[ch] -= 1
            if indeg[ch] == 0:
                q.append(ch)
    if len(ordered) < len(rels):
        seen = {r.rel_id for r in ordered}
        for r in rels:
            if r.rel_id not in seen:
                ordered.append(r)
    return ordered


def canonical_keys(
    rels: list[RelRecord], prop_id_to_seq: dict[int, int] | None = None
) -> dict[int, tuple[Any, ...]]:
    """构造每条关系的规范键，用于去重与比对；前提在 J/M/I 下按无序集合归一化。"""
    def map_prop(pid: int) -> int:
        return prop_id_to_seq[pid] if prop_id_to_seq is not None and pid in prop_id_to_seq else pid

    keys: dict[int, tuple[Any, ...]] = {}
    for r in topological_order(rels):
        mapped = [map_prop(p) for p in r.premise_prop_ids]
        premises = tuple(sorted(set(mapped))) if (r.rel_code in UNORDERED_TYPES or len(mapped) > 1) else tuple(mapped)
        if r.target_type == "NONE":
            concl: Any = None
        elif r.target_type == "PROP" and r.target_prop_id is not None:
            concl = ("P", map_prop(r.target_prop_id))
        elif r.target_type == "REL" and r.target_rel_id is not None:
            concl = ("R", keys.get(r.target_rel_id, ("ID", r.target_rel_id)))
        else:
            concl = None
        keys[r.rel_id] = (r.rel_code, premises, concl)
    return keys


def format_notations(rels: list[RelRecord], prop_id_to_seq: dict[int, int]) -> dict[int, str]:
    """按 DR15 渲染形式化符号：S(a,b)、A(a,b)、A(a,S(b,c))、J(a,b,…)→c、M(a,b)→c、I(a,b,…)。"""
    out: dict[int, str] = {}
    for r in topological_order(rels):
        seqs = [str(prop_id_to_seq.get(p, p)) for p in sorted(r.premise_prop_ids, key=lambda x: prop_id_to_seq.get(x, x))]
        p_str = ",".join(seqs)
        if r.target_type == "NONE" or r.rel_code == "I":
            out[r.rel_id] = f"{r.rel_code}({p_str})"
            continue
        if r.target_type == "PROP" and r.target_prop_id is not None:
            t_str = str(prop_id_to_seq.get(r.target_prop_id, r.target_prop_id))
        elif r.target_type == "REL" and r.target_rel_id is not None:
            t_str = out.get(r.target_rel_id, f"R#{r.target_rel_id}")
        else:
            t_str = "?"
        if r.rel_code in ("J", "M"):
            out[r.rel_id] = f"{r.rel_code}({p_str})→{t_str}"
        else:
            out[r.rel_id] = f"{r.rel_code}({p_str},{t_str})"
    return out


def find_dependent_relations(rels: list[RelRecord], target_rel_id: int) -> list[int]:
    """找出直接或间接指向 target_rel_id 的所有反对关系 ID（用于删除级联提示）。"""
    children: dict[int, list[int]] = {}
    for r in rels:
        if r.target_type == "REL" and r.target_rel_id is not None:
            children.setdefault(r.target_rel_id, []).append(r.rel_id)
    found: list[int] = []
    q = deque(children.get(target_rel_id, []))
    seen = set()
    while q:
        rid = q.popleft()
        if rid in seen:
            continue
        seen.add(rid)
        found.append(rid)
        for nxt in children.get(rid, []):
            q.append(nxt)
    return found


def find_relations_referencing_prop(rels: list[RelRecord], prop_id: int) -> list[int]:
    """找出引用指定命题（前提或结论）及递归指向这些关系的所有关系 ID。"""
    direct = {
        r.rel_id
        for r in rels
        if prop_id in r.premise_prop_ids
        or (r.target_type == "PROP" and r.target_prop_id == prop_id)
    }
    all_ids = set(direct)
    for rid in list(direct):
        all_ids.update(find_dependent_relations(rels, rid))
    return sorted(all_ids)
