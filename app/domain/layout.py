"""论证图分层自动布局（结论在上、前提在下；多连通分量 + DFS 环路打断 + 重心降交叉）。"""
from __future__ import annotations

from collections import deque

from app.domain.model import RelRecord


def compute_auto_layout(
    prop_ids: list[int],
    rels: list[RelRecord],
    prop_id_to_seq: dict[int, int] | None = None,
    x_gap: float = 110.0,
    y_gap: float = 110.0,
    comp_gap: float = 90.0,
    pad_x: float = 70.0,
    pad_y: float = 65.0,
) -> dict[str, dict[str, float]]:
    """返回 { str(prop_id): { 'x': float, 'y': float } }，y=0 在上方（结论层）。"""
    if not prop_ids:
        return {}
    seq_of = lambda pid: (prop_id_to_seq.get(pid, pid) if prop_id_to_seq else pid)
    node_set = set(prop_ids)
    # 收集有向边 u -> v（u 为前提，v 为结论）及无向边（用于连通分量）
    rel_by_id = {r.rel_id: r for r in rels}
    edges: list[tuple[int, int]] = []
    undir: dict[int, set[int]] = {u: set() for u in prop_ids}

    for r in rels:
        prems = [p for p in r.premise_prop_ids if p in node_set]
        if r.target_type == "PROP" and r.target_prop_id in node_set:
            t = r.target_prop_id
            for p in prems:
                edges.append((p, t))
                undir[p].add(t)
                undir[t].add(p)
        elif r.target_type == "REL" and r.target_rel_id in rel_by_id:
            tr = rel_by_id[r.target_rel_id]
            anchor = tr.target_prop_id if tr.target_prop_id in node_set else (tr.premise_prop_ids[0] if tr.premise_prop_ids else None)
            if anchor in node_set:
                for p in prems:
                    undir[p].add(anchor)
                    undir[anchor].add(p)
                    edges.append((p, anchor))
        elif r.target_type == "NONE" and len(prems) >= 2:
            for i in range(len(prems) - 1):
                a, b = prems[i], prems[i + 1]
                undir[a].add(b)
                undir[b].add(a)

    # 1. 弱连通分量拆分（Graph.Multi）
    seen: set[int] = set()
    comps: list[list[int]] = []
    for u in sorted(prop_ids, key=seq_of):
        if u in seen:
            continue
        comp: list[int] = []
        q = deque([u])
        seen.add(u)
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nb in sorted(undir[cur], key=seq_of):
                if nb not in seen:
                    seen.add(nb)
                    q.append(nb)
        comps.append(comp)
    # 含多节点的分量排在前面，孤立节点打包放在右侧紧凑列
    multi_comps = sorted([c for c in comps if len(c) > 1], key=lambda c: (-len(c), seq_of(c[0])))
    singles = sorted([c[0] for c in comps if len(c) == 1], key=seq_of)

    positions: dict[str, dict[str, float]] = {}
    cursor_x = pad_x
    max_y_used = pad_y + y_gap

    for comp in multi_comps:
        cset = set(comp)
        out_adj: dict[int, list[int]] = {u: [] for u in comp}
        for u, v in edges:
            if u in cset and v in cset and u != v and v not in out_adj[u]:
                out_adj[u].append(v)

        # 2. DFS 临时去除回边，保证 DAG
        color = {u: 0 for u in comp}
        dag_out: dict[int, list[int]] = {u: [] for u in comp}
        dag_in: dict[int, list[int]] = {u: [] for u in comp}

        def dfs(u: int) -> None:
            color[u] = 1
            for v in out_adj[u]:
                if color[v] == 1:
                    continue
                dag_out[u].append(v)
                dag_in[v].append(u)
                if color[v] == 0:
                    dfs(v)
            color[u] = 2

        for u in sorted(comp, key=seq_of):
            if color[u] == 0:
                dfs(u)

        # 3. 赋层：无出边结论置第 0 层，前提位于结论下方（layer 递增）
        layer: dict[int, int] = {}

        def get_layer(u: int) -> int:
            if u in layer:
                return layer[u]
            if not dag_out[u]:
                layer[u] = 0
            else:
                layer[u] = max(get_layer(v) + 1 for v in dag_out[u])
            return layer[u]

        for u in comp:
            get_layer(u)

        max_l = max(layer.values(), default=0)
        layers: list[list[int]] = [
            sorted([u for u in comp if layer[u] == lv], key=seq_of)
            for lv in range(max_l + 1)
        ]

        # 4. 4 轮重心法降交叉
        for _ in range(4):
            pos_idx = {u: i for row in layers for i, u in enumerate(row)}
            for lv in range(1, max_l + 1):
                layers[lv].sort(
                    key=lambda u: (
                        sum(pos_idx[v] for v in dag_out[u]) / len(dag_out[u]) if dag_out[u] else pos_idx[u],
                        seq_of(u),
                    )
                )
            pos_idx = {u: i for row in layers for i, u in enumerate(row)}
            for lv in range(max_l - 1, -1, -1):
                layers[lv].sort(
                    key=lambda u: (
                        sum(pos_idx[p] for p in dag_in[u]) / len(dag_in[u]) if dag_in[u] else pos_idx[u],
                        seq_of(u),
                    )
                )

        max_cols = max(len(row) for row in layers)
        comp_w = max(1, max_cols - 1) * x_gap
        for lv, row in enumerate(layers):
            row_w = max(0, len(row) - 1) * x_gap
            offset_x = cursor_x + (comp_w - row_w) / 2.0
            for i, u in enumerate(row):
                positions[str(u)] = {
                    "x": round(offset_x + i * x_gap, 1),
                    "y": round(pad_y + lv * y_gap, 1),
                }
        max_y_used = max(max_y_used, pad_y + max_l * y_gap)
        cursor_x += comp_w + x_gap * 0.6 + min(comp_gap, 36.0)

    if singles:
        if not multi_comps:
            cols = max(2, min(6, len(singles)))
            for idx, u in enumerate(singles):
                positions[str(u)] = {
                    "x": round(pad_x + (idx % cols) * (x_gap * 0.9), 1),
                    "y": round(pad_y + (idx // cols) * (y_gap * 0.85), 1),
                }
        elif len(singles) <= 2 and (cursor_x - pad_x) >= 360.0 and (max_y_used - pad_y) <= y_gap * 1.5:
            # 宽而矮的单分量图：将 1~2 个孤立节点居中置于下方，避免横向拉长导致缩放过小
            multi_span = max(0.0, cursor_x - pad_x - x_gap * 0.6 - min(comp_gap, 36.0))
            row_w = max(0.0, len(singles) - 1) * (x_gap * 0.85)
            ox = pad_x + (multi_span - row_w) / 2.0
            by = max_y_used + y_gap * 0.78
            for idx, u in enumerate(singles):
                positions[str(u)] = {
                    "x": round(ox + idx * (x_gap * 0.85), 1),
                    "y": round(by, 1),
                }
        else:
            rows = max(2, min(4, int((max_y_used - pad_y) / (y_gap * 0.72)) + 1))
            for idx, u in enumerate(singles):
                col = idx // rows
                row = idx % rows
                positions[str(u)] = {
                    "x": round(cursor_x + col * (x_gap * 0.82), 1),
                    "y": round(pad_y + row * (y_gap * 0.72), 1),
                }

    return positions
