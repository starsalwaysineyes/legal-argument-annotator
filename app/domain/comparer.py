"""命题与关系比对算法（UC17 练习、UC18 自查、UC12 裁定并排聚类）。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.model import RelRecord, SpanItem
from app.domain.notation import canonical_keys, format_notations

_EDGE_PUNCT = set(" \t\r\n\u3000，。！？；：、‘’“”（）()【】[]《》<>—…-·,.!?;:\"'`~")


def strip_edge_punct(text: str, start: int, end: int) -> tuple[int, int]:
    """去除两端空白与标点后的规范区间 [s, e)（Check.Prop.Range）。"""
    s, e = start, end
    while s < e and s < len(text) and text[s] in _EDGE_PUNCT:
        s += 1
    while e > s and e - 1 < len(text) and text[e - 1] in _EDGE_PUNCT:
        e -= 1
    return (s, e) if s < e else (start, end)


def span_iou(a_start: int, a_end: int, b_start: int, b_end: int) -> float:
    inter = max(0, min(a_end, b_end) - max(a_start, b_start))
    if inter == 0:
        return 0.0
    union = max(a_end, b_end) - min(a_start, b_start)
    return inter / union if union > 0 else 0.0


def calc_consistency_rate(match_cnt: int, base_cnt: int, extra_cnt: int) -> float | None:
    """Check.Rate：一致条数 ÷ (基准条数 + 多标条数)，百分比保留 2 位；分母为 0 返回 None。"""
    denom = base_cnt + extra_cnt
    if denom <= 0:
        return None
    return round(100.0 * match_cnt / denom, 2)


@dataclass(frozen=True)
class DiffRow:
    subject: str                             # PROP / REL
    diff_type: str                           # MATCH / LABEL_DIFF / SPAN_DIFF / MISS / EXTRA / REL_TYPE_DIFF / REL_ARG_DIFF
    is_match: bool
    ref_notation: str
    std_label_id: int | None
    my_label_id: int | None
    std_code: str
    my_code: str
    std_text: str
    my_text: str
    quote_snippet: str
    hint: str


def compare_propositions(
    reasoning_text: str,
    mine: list[SpanItem],
    base: list[SpanItem],
    iou_threshold: float = 0.6,
    ignore_edge_punct: bool = True,
) -> tuple[list[DiffRow], float | None, dict[str, int]]:
    """按 item_kind（PROP / NON_ARG）分别执行贪心 IoU 对齐并输出全量 DiffRow（含 MATCH）。"""
    rows: list[DiffRow] = []
    stats = {"hit": 0, "label_diff": 0, "span_diff": 0, "miss": 0, "extra": 0, "base": 0}

    for kind in ("PROP", "NON_ARG"):
        a_list = [x for x in mine if x.item_kind == kind]
        b_list = [x for x in base if x.item_kind == kind]
        if kind == "PROP":
            stats["base"] += len(b_list)

        pairs: list[tuple[float, int, int]] = []
        for ai, a in enumerate(a_list):
            for bi, b in enumerate(b_list):
                score = span_iou(a.char_start, a.char_end, b.char_start, b.char_end)
                if score >= iou_threshold:
                    pairs.append((score, ai, bi))
        pairs.sort(key=lambda x: (-x[0], x[2], x[1]))

        used_a: set[int] = set()
        used_b: set[int] = set()
        matched: list[tuple[int, int]] = []
        for _, ai, bi in pairs:
            if ai in used_a or bi in used_b:
                continue
            used_a.add(ai)
            used_b.add(bi)
            matched.append((ai, bi))

        for ai, bi in matched:
            a, b = a_list[ai], b_list[bi]
            if ignore_edge_punct:
                sa = strip_edge_punct(reasoning_text, a.char_start, a.char_end)
                sb = strip_edge_punct(reasoning_text, b.char_start, b.char_end)
                same_span = sa == sb
            else:
                same_span = (a.char_start, a.char_end) == (b.char_start, b.char_end)
            same_label = (a.label_code == b.label_code) and bool(b.label_code)
            ref = f"#{b.seq_no}" if b.seq_no else "非论证"
            if same_span and same_label:
                dtype, ok = "MATCH", True
                if kind == "PROP":
                    stats["hit"] += 1
            elif same_span and not same_label:
                dtype, ok = "LABEL_DIFF", False
                if kind == "PROP":
                    stats["label_diff"] += 1
            else:
                dtype, ok = "SPAN_DIFF", False
                if kind == "PROP":
                    stats["span_diff"] += 1
            hint = b.explain or ("" if ok else f"标准为 {b.label_code} {b.label_name}（[{b.char_start},{b.char_end})）。")
            rows.append(
                DiffRow(
                    subject="PROP",
                    diff_type=dtype,
                    is_match=ok,
                    ref_notation=ref,
                    std_label_id=b.label_id,
                    my_label_id=a.label_id,
                    std_code=b.label_code,
                    my_code=a.label_code,
                    std_text=f"{b.label_code} {b.label_name}".strip(),
                    my_text=f"{a.label_code} {a.label_name}".strip() if a.label_code else "待定性",
                    quote_snippet=b.quote or reasoning_text[b.char_start:b.char_end],
                    hint=hint,
                )
            )

        for bi, b in enumerate(b_list):
            if bi in used_b:
                continue
            if kind == "PROP":
                stats["miss"] += 1
            ref = f"#{b.seq_no}" if b.seq_no else "非论证"
            rows.append(
                DiffRow(
                    subject="PROP",
                    diff_type="MISS",
                    is_match=False,
                    ref_notation=ref,
                    std_label_id=b.label_id,
                    my_label_id=None,
                    std_code=b.label_code,
                    my_code="",
                    std_text=f"{b.label_code} {b.label_name}".strip(),
                    my_text="未标注",
                    quote_snippet=b.quote or reasoning_text[b.char_start:b.char_end],
                    hint=b.explain or f"漏标：{b.label_code} {b.label_name}。",
                )
            )

        for ai, a in enumerate(a_list):
            if ai in used_a:
                continue
            if kind == "PROP":
                stats["extra"] += 1
            rows.append(
                DiffRow(
                    subject="PROP",
                    diff_type="EXTRA",
                    is_match=False,
                    ref_notation="多标",
                    std_label_id=None,
                    my_label_id=a.label_id,
                    std_code="",
                    my_code=a.label_code,
                    std_text="无",
                    my_text=f"{a.label_code} {a.label_name}".strip() if a.label_code else "待定性",
                    quote_snippet=a.quote or reasoning_text[a.char_start:a.char_end],
                    hint="标准答案未将该片段划定为同类条目。",
                )
            )

    rate = calc_consistency_rate(stats["hit"], stats["base"], stats["extra"])
    return rows, rate, stats


def compare_relations(
    mine: list[RelRecord],
    base: list[RelRecord],
    prop_id_to_seq: dict[int, int],
) -> tuple[list[DiffRow], float | None, dict[str, int]]:
    """三轮规范键关系比对（两者均建立在同一套标准/最终命题上）。"""
    my_keys = canonical_keys(mine, prop_id_to_seq)
    base_keys = canonical_keys(base, prop_id_to_seq)
    my_not = format_notations(mine, prop_id_to_seq)
    base_not = format_notations(base, prop_id_to_seq)

    used_m: set[int] = set()
    used_b: set[int] = set()
    rows: list[DiffRow] = []
    stats = {"hit": 0, "type_diff": 0, "arg_diff": 0, "miss": 0, "extra": 0, "base": len(base)}

    def add_pair(m: RelRecord, b: RelRecord, dtype: str, ok: bool, hint_default: str) -> None:
        used_m.add(m.rel_id)
        used_b.add(b.rel_id)
        rows.append(
            DiffRow(
                subject="REL",
                diff_type=dtype,
                is_match=ok,
                ref_notation=base_not[b.rel_id],
                std_label_id=None,
                my_label_id=None,
                std_code=b.rel_code,
                my_code=m.rel_code,
                std_text=base_not[b.rel_id],
                my_text=my_not[m.rel_id],
                quote_snippet=base_not[b.rel_id],
                hint=b.explain or hint_default,
            )
        )

    # 第 1 轮：规范键完全一致
    for b in base:
        for m in mine:
            if m.rel_id in used_m:
                continue
            if my_keys[m.rel_id] == base_keys[b.rel_id]:
                stats["hit"] += 1
                add_pair(m, b, "MATCH", True, "")
                break

    # 第 2 轮：前提与结论相同，仅类型不同
    for b in base:
        if b.rel_id in used_b:
            continue
        _, bp, bc = base_keys[b.rel_id]
        for m in mine:
            if m.rel_id in used_m:
                continue
            _, mp, mc = my_keys[m.rel_id]
            if mp == bp and mc == bc:
                stats["type_diff"] += 1
                add_pair(m, b, "REL_TYPE_DIFF", False, f"前提与结论一致，但标准关系类型为 {b.rel_code}。")
                break

    # 第 3 轮：同类型且结论相同（或同一关系 I 有交集）
    for b in base:
        if b.rel_id in used_b:
            continue
        bt, bp, bc = base_keys[b.rel_id]
        for m in mine:
            if m.rel_id in used_m:
                continue
            mt, mp, mc = my_keys[m.rel_id]
            if mt != bt:
                continue
            same_concl = (bc is not None and mc == bc) or (bc is None and mc is None and bool(set(bp) & set(mp)))
            if same_concl:
                stats["arg_diff"] += 1
                add_pair(m, b, "REL_ARG_DIFF", False, f"关系类型正确，但前提或结论与标准 {base_not[b.rel_id]} 不同。")
                break

    for b in base:
        if b.rel_id not in used_b:
            stats["miss"] += 1
            rows.append(
                DiffRow(
                    subject="REL",
                    diff_type="MISS",
                    is_match=False,
                    ref_notation=base_not[b.rel_id],
                    std_label_id=None,
                    my_label_id=None,
                    std_code=b.rel_code,
                    my_code="",
                    std_text=base_not[b.rel_id],
                    my_text="未标注",
                    quote_snippet=base_not[b.rel_id],
                    hint=b.explain or f"漏标关系：{base_not[b.rel_id]}。",
                )
            )

    for m in mine:
        if m.rel_id not in used_m:
            stats["extra"] += 1
            rows.append(
                DiffRow(
                    subject="REL",
                    diff_type="EXTRA",
                    is_match=False,
                    ref_notation=my_not[m.rel_id],
                    std_label_id=None,
                    my_label_id=None,
                    std_code="",
                    my_code=m.rel_code,
                    std_text="无",
                    my_text=my_not[m.rel_id],
                    quote_snippet=my_not[m.rel_id],
                    hint="标准答案未包含该关系。",
                )
            )

    rate = calc_consistency_rate(stats["hit"], stats["base"], stats["extra"])
    return rows, rate, stats


def cluster_prop_candidates(
    by_user: dict[int, list[SpanItem]],
    iou_threshold: float = 0.5,
) -> list[dict[str, Any]]:
    """命题裁定并排聚类（Compare.Rule.Prop：全体起止位置与标签完全相同才标 unanimous）。"""
    all_users = sorted(by_user.keys())
    clusters: list[dict[str, Any]] = []
    for uid in all_users:
        for sp in sorted(by_user[uid], key=lambda x: (x.char_start, x.char_end)):
            placed = False
            for cl in clusters:
                if uid in cl["entries"]:
                    continue
                if span_iou(sp.char_start, sp.char_end, cl["char_start"], cl["char_end"]) >= iou_threshold:
                    cl["entries"][uid] = sp
                    cl["char_start"] = min(cl["char_start"], sp.char_start)
                    cl["char_end"] = max(cl["char_end"], sp.char_end)
                    placed = True
                    break
            if not placed:
                clusters.append({
                    "char_start": sp.char_start,
                    "char_end": sp.char_end,
                    "entries": {uid: sp},
                })
    clusters.sort(key=lambda c: (c["char_start"], c["char_end"]))
    for cl in clusters:
        entries = cl["entries"]
        unanimous = False
        if all_users and len(entries) == len(all_users):
            sigs = {(s.item_kind, s.char_start, s.char_end, s.label_code) for s in entries.values()}
            unanimous = len(sigs) == 1
        cl["unanimous"] = unanimous
        cl["group_key"] = f"P:{cl['char_start']}:{cl['char_end']}"
    return clusters
