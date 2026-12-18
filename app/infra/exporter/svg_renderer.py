"""服务端 UI5 规范论证图 SVG 生成器及 PNG/JPG 光栅化（CairoSVG + Pillow）。"""
from __future__ import annotations

import io
import math
from html import escape

from app.domain.layout import compute_auto_layout
from app.domain.model import RelRecord
from app.domain.notation import topological_order

TONE_COLORS = {
    "SF": ("#E7F5FF", "#1C7ED6", "#1864AB"),
    "GF": ("#E6FCF5", "#0CA678", "#087F5B"),
    "SM": ("#FFF4E6", "#E8590C", "#D9480F"),
    "GM": ("#F3F0FF", "#7048E8", "#5F3DC4"),
}
NODE_W, NODE_H = 54, 38


def render_svg(
    props: list[dict],
    rels: list[dict],
    positions: dict[str, dict[str, float]] | None = None,
) -> str:
    """props: [{item_id, seq_no, root_code}], rels: [{rel_id, rel_code, premise_prop_ids, target_type, target_prop_id, target_rel_id}]."""
    prop_ids = [p["item_id"] for p in props]
    seq_map = {p["item_id"]: p["seq_no"] for p in props}
    rel_recs = [
        RelRecord(
            rel_id=r["rel_id"],
            rel_code=r["rel_code"],
            premise_prop_ids=tuple(r["premise_prop_ids"]),
            target_type=r["target_type"],
            target_prop_id=r.get("target_prop_id"),
            target_rel_id=r.get("target_rel_id"),
        )
        for r in rels
    ]
    pos = dict(positions or {})
    if not pos or any(str(pid) not in pos for pid in prop_ids):
        auto = compute_auto_layout(prop_ids, rel_recs, seq_map)
        for k, v in auto.items():
            pos.setdefault(k, v)

    if not prop_ids:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="120"><rect width="100%" height="100%" fill="#FFFFFF"/></svg>'

    xs = [pos[str(pid)]["x"] for pid in prop_ids]
    ys = [pos[str(pid)]["y"] for pid in prop_ids]
    pad = 75
    min_x, max_x = min(xs) - pad, max(xs) + pad
    min_y, max_y = min(ys) - pad, max(ys) + pad
    w = max(360, int(max_x - min_x))
    h = max(220, int(max_y - min_y))

    def pt(pid: int) -> tuple[float, float]:
        c = pos[str(pid)]
        return (c["x"] - min_x, c["y"] - min_y)

    def clip_edge(x1: float, y1: float, x2: float, y2: float, margin: float = 24.0) -> tuple[float, float]:
        dx, dy = x2 - x1, y2 - y1
        d = math.hypot(dx, dy)
        if d <= margin + 1:
            return x2, y2
        return x2 - dx / d * margin, y2 - dy / d * margin

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        "<defs>"
        '<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#334155"/></marker>'
        '<marker id="arr-red" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#E03131"/></marker>'
        "</defs>",
        '<rect width="100%" height="100%" fill="#FFFFFF"/>',
    ]

    anchors: dict[int, tuple[float, float]] = {}

    # 同一关系矩形框（放在底层）
    for r in rel_recs:
        if r.target_type == "NONE" or r.rel_code == "I":
            pts = [pt(pid) for pid in r.premise_prop_ids if str(pid) in pos]
            if len(pts) < 2:
                continue
            rx0 = min(p[0] for p in pts) - NODE_W / 2 - 12
            ry0 = min(p[1] for p in pts) - NODE_H / 2 - 12
            rx1 = max(p[0] for p in pts) + NODE_W / 2 + 12
            ry1 = max(p[1] for p in pts) + NODE_H / 2 + 12
            parts.append(
                f'<rect x="{rx0:.1f}" y="{ry0:.1f}" width="{rx1-rx0:.1f}" height="{ry1-ry0:.1f}" '
                'rx="10" fill="rgba(59,91,219,0.04)" stroke="#495057" stroke-width="1.4" stroke-dasharray="5 3"/>'
            )
            mx, my = (rx0 + rx1) / 2, (ry0 + ry1) / 2
            parts.append(
                f'<rect x="{mx-9:.1f}" y="{ry0-9:.1f}" width="18" height="16" rx="3" fill="#FFFFFF" stroke="#495057" stroke-width="1"/>'
                f'<text x="{mx:.1f}" y="{ry0+3:.1f}" text-anchor="middle" font-family="DejaVu Sans,sans-serif" font-size="11" font-weight="bold" fill="#334155">/</text>'
            )
            anchors[r.rel_id] = (mx, my)

    # 有向关系按拓扑序绘制，支持 A 指向另一条关系的 anchor
    for r in topological_order(rel_recs):
        if r.target_type == "NONE" or r.rel_code == "I":
            continue
        p_pts = [pt(pid) for pid in r.premise_prop_ids if str(pid) in pos]
        if not p_pts:
            continue
        if r.target_type == "PROP" and r.target_prop_id in seq_map:
            tx, ty = pt(r.target_prop_id)
            t_margin = 24.0
        elif r.target_type == "REL" and r.target_rel_id in anchors:
            tx, ty = anchors[r.target_rel_id]
            t_margin = 10.0
        else:
            continue

        if r.rel_code in ("J", "M") or len(p_pts) > 1:
            ax_x = sum(p[0] for p in p_pts) / len(p_pts)
            avg_py = sum(p[1] for p in p_pts) / len(p_pts)
            ax_y = avg_py + (ty - avg_py) * 0.45
            for px, py in p_pts:
                sx, sy = clip_edge(ax_x, ax_y, px, py, 21.0)
                ex, ey = clip_edge(px, py, ax_x, ax_y, 9.0)
                parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="#334155" stroke-width="1.6"/>')
            ex, ey = clip_edge(ax_x, ax_y, tx, ty, t_margin)
            parts.append(f'<line x1="{ax_x:.1f}" y1="{ax_y:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="#334155" stroke-width="1.8" marker-end="url(#arr)"/>')
            badge_col = "#3B5BDB" if r.rel_code == "J" else "#0CA678"
            parts.append(
                f'<circle cx="{ax_x:.1f}" cy="{ax_y:.1f}" r="9" fill="#FFFFFF" stroke="{badge_col}" stroke-width="1.8"/>'
                f'<text x="{ax_x:.1f}" y="{ax_y+4:.1f}" text-anchor="middle" font-family="DejaVu Sans,sans-serif" font-size="12" font-weight="bold" fill="{badge_col}">+</text>'
                f'<text x="{ax_x+12:.1f}" y="{ax_y-6:.1f}" font-family="DejaVu Sans,sans-serif" font-size="9" font-weight="bold" fill="{badge_col}">{escape(r.rel_code)}</text>'
            )
            anchors[r.rel_id] = (ax_x, ax_y)
        else:
            px, py = p_pts[0]
            sx, sy = clip_edge(tx, ty, px, py, 22.0)
            ex, ey = clip_edge(px, py, tx, ty, t_margin)
            is_opp = r.rel_code == "A"
            stroke = "#E03131" if is_opp else "#334155"
            dash = ' stroke-dasharray="6 4"' if is_opp else ""
            marker = "url(#arr-red)" if is_opp else "url(#arr)"
            parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="{stroke}" stroke-width="1.7"{dash} marker-end="{marker}"/>')
            mx, my = (sx + ex) / 2, (sy + ey) / 2
            if is_opp:
                parts.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="5.5" fill="#FFFFFF" stroke="#E03131" stroke-width="2"/>')
            else:
                parts.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="5.0" fill="#334155"/>')
            anchors[r.rel_id] = (mx, my)

    # 命题节点（只显示序号，颜色按一级标签）
    for p in props:
        cx, cy = pt(p["item_id"])
        bg, bd, fg = TONE_COLORS.get(p.get("root_code", "SF"), ("#F1F3F5", "#495057", "#212529"))
        parts.append(
            f'<rect x="{cx-NODE_W/2:.1f}" y="{cy-NODE_H/2:.1f}" width="{NODE_W}" height="{NODE_H}" '
            f'rx="7" fill="{bg}" stroke="{bd}" stroke-width="2"/>'
            f'<text x="{cx:.1f}" y="{cy+5:.1f}" text-anchor="middle" font-family="DejaVu Sans,sans-serif" '
            f'font-size="14" font-weight="bold" fill="{fg}">{p["seq_no"]}</text>'
        )

    parts.append("</svg>")
    return "".join(parts)


def svg_to_png(svg_text: str, scale: float = 2.0) -> bytes:
    import cairosvg

    return cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), scale=scale)


def png_to_jpg(png_bytes: bytes) -> bytes:
    from PIL import Image

    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    bg = Image.new("RGB", img.size, (255, 255, 255))
    bg.paste(img, mask=img.split()[3])
    buf = io.BytesIO()
    bg.save(buf, format="JPEG", quality=92)
    return buf.getvalue()
