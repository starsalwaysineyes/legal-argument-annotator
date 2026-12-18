/**
 * 交互式 UI5 规范 SVG 论证图组件。
 * 支持：拖拽节点、滚轮缩放(25%~400%)、空白平移、点击/连线模式（含 A 指向另一条关系）、
 * 关系类型筛选、点击聚焦高亮、自动布局与撤销栈、500ms 防抖保存。
 */
import { esc, toneOf } from './ui.js';

const TONE_MAP = {
  sf: { fill: '#E7F5FF', stroke: '#1C7ED6', text: '#1864AB' },
  gf: { fill: '#E6FCF5', stroke: '#0CA678', text: '#087F5B' },
  sm: { fill: '#FFF4E6', stroke: '#E8590C', text: '#D9480F' },
  gm: { fill: '#F3F0FF', stroke: '#7048E8', text: '#5F3DC4' },
  na: { fill: '#F1F3F5', stroke: '#495057', text: '#212529' },
};
const NW = 54;
const NH = 38;
const NS = 'http://www.w3.org/2000/svg';

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== undefined && v !== null) el.setAttribute(k, String(v));
  }
  return el;
}

function topoOrder(rels) {
  const byId = new Map(rels.map((r) => [r.rel_id, r]));
  const indeg = new Map(rels.map((r) => [r.rel_id, 0]));
  const ch = new Map(rels.map((r) => [r.rel_id, []]));
  for (const r of rels) {
    if (r.target_type === 'REL' && byId.has(r.target_rel_id)) {
      ch.get(r.target_rel_id).push(r.rel_id);
      indeg.set(r.rel_id, (indeg.get(r.rel_id) || 0) + 1);
    }
  }
  const q = rels.filter((r) => indeg.get(r.rel_id) === 0).map((r) => r.rel_id);
  const out = [];
  while (q.length) {
    const id = q.shift();
    out.push(byId.get(id));
    for (const nxt of ch.get(id) || []) {
      indeg.set(nxt, indeg.get(nxt) - 1);
      if (indeg.get(nxt) === 0) q.push(nxt);
    }
  }
  if (out.length < rels.length) {
    const seen = new Set(out.map((r) => r.rel_id));
    for (const r of rels) if (!seen.has(r.rel_id)) out.push(r);
  }
  return out;
}

function clip(x1, y1, x2, y2, margin) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const d = Math.hypot(dx, dy);
  if (d <= margin + 1) return [x2, y2];
  return [x2 - (dx / d) * margin, y2 - (dy / d) * margin];
}

/** 轻量客户端分层自动布局（结论在上、前提在下），供裁定预览等场景使用。 */
export function quickAutoLayout(props, rels) {
  const ids = (props || []).map((p) => p.item_id);
  const seq = new Map((props || []).map((p) => [p.item_id, p.seq_no || p.item_id]));
  const idSet = new Set(ids);
  const byRel = new Map((rels || []).map((r) => [r.rel_id, r]));
  const out = new Map(ids.map((u) => [u, []]));
  const undir = new Map(ids.map((u) => [u, new Set()]));
  const addEdge = (u, v) => {
    if (!idSet.has(u) || !idSet.has(v) || u === v) return;
    if (!out.get(u).includes(v)) out.get(u).push(v);
    undir.get(u).add(v); undir.get(v).add(u);
  };
  for (const r of rels || []) {
    const prems = (r.premise_prop_ids || []).filter((id) => idSet.has(id));
    if (r.target_type === 'PROP' && idSet.has(r.target_prop_id)) {
      prems.forEach((p) => addEdge(p, r.target_prop_id));
    } else if (r.target_type === 'REL' && byRel.has(r.target_rel_id)) {
      const tr = byRel.get(r.target_rel_id);
      const anc = idSet.has(tr.target_prop_id) ? tr.target_prop_id : (tr.premise_prop_ids || [])[0];
      prems.forEach((p) => addEdge(p, anc));
    } else if (r.target_type === 'NONE' && prems.length >= 2) {
      for (let i = 0; i < prems.length - 1; i++) {
        undir.get(prems[i]).add(prems[i + 1]); undir.get(prems[i + 1]).add(prems[i]);
      }
    }
  }
  const seen = new Set();
  const comps = [];
  for (const u of [...ids].sort((a, b) => seq.get(a) - seq.get(b))) {
    if (seen.has(u)) continue;
    const comp = []; const q = [u]; seen.add(u);
    while (q.length) {
      const c = q.shift(); comp.push(c);
      for (const nb of undir.get(c)) if (!seen.has(nb)) { seen.add(nb); q.push(nb); }
    }
    comps.push(comp);
  }
  const multi = comps.filter((c) => c.length > 1).sort((a, b) => b.length - a.length);
  const singles = comps.filter((c) => c.length === 1).map((c) => c[0]).sort((a, b) => seq.get(a) - seq.get(b));
  const pos = {};
  let cx = 70;
  let maxY = 180;
  for (const comp of multi) {
    const layer = new Map();
    const vis = new Set();
    const getL = (u) => {
      if (layer.has(u)) return layer.get(u);
      if (vis.has(u)) return 0;
      vis.add(u);
      const nxt = out.get(u).filter((v) => comp.includes(v));
      const lv = nxt.length ? Math.max(...nxt.map((v) => getL(v) + 1)) : 0;
      layer.set(u, lv);
      return lv;
    };
    comp.forEach(getL);
    const maxL = Math.max(0, ...layer.values());
    const rows = Array.from({ length: maxL + 1 }, (_, lv) =>
      comp.filter((u) => layer.get(u) === lv).sort((a, b) => seq.get(a) - seq.get(b))
    );
    const cw = Math.max(1, Math.max(...rows.map((r) => r.length)) - 1) * 105;
    rows.forEach((row, lv) => {
      const rw = Math.max(0, row.length - 1) * 105;
      const ox = cx + (cw - rw) / 2;
      row.forEach((u, i) => { pos[String(u)] = { x: ox + i * 105, y: 70 + lv * 100 }; });
    });
    maxY = Math.max(maxY, 70 + maxL * 100);
    cx += cw + 120;
  }
  if (singles.length) {
    if (!multi.length) {
      const cols = Math.max(2, Math.min(6, singles.length));
      singles.forEach((u, i) => { pos[String(u)] = { x: 70 + (i % cols) * 95, y: 75 + Math.floor(i / cols) * 85 }; });
    } else {
      const rc = Math.max(2, Math.min(4, Math.floor((maxY - 70) / 76) + 1));
      singles.forEach((u, i) => { pos[String(u)] = { x: cx + Math.floor(i / rc) * 86, y: 70 + (i % rc) * 76 }; });
    }
  }
  return pos;
}

export class ArgumentGraph {
  constructor(container, opts = {}) {
    this.container = container;
    this.readonly = !!opts.readonly;
    this.onNodeClick = opts.onNodeClick || null;
    this.onEdgeClick = opts.onEdgeClick || null;
    this.onLayoutChange = opts.onLayoutChange || null;
    this.onAutoLayout = opts.onAutoLayout || null;

    this.props = [];
    this.rels = [];
    this.positions = {};
    this.pendingPremises = new Set();
    this.selectedPropId = null;
    this.selectedRelId = null;
    this.focusPropId = null;
    this.hiddenTypes = new Set();
    this.undoStack = [];
    this.scale = 1;
    this.tx = 20;
    this.ty = 20;
    this._saveTimer = null;

    this._buildDom();
  }

  _buildDom() {
    this.container.innerHTML = '';
    this.container.classList.add('graph-wrap');
    this.svg = svgEl('svg');
    this.svg.innerHTML = `
      <defs>
        <marker id="g-arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#334155"/>
        </marker>
        <marker id="g-arr-red" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#E03131"/>
        </marker>
      </defs>
    `;
    this.viewport = svgEl('g');
    this.svg.appendChild(this.viewport);
    this.container.appendChild(this.svg);

    this.tip = document.createElement('div');
    this.tip.className = 'graph-tip';
    this.container.appendChild(this.tip);

    const legend = document.createElement('div');
    legend.className = 'graph-legend';
    legend.innerHTML = `
      <span><b>●</b> 支持 S</span>
      <span style="color:#E03131;"><b>○</b> 反对 A</span>
      <span style="color:#3B5BDB;"><b>⊕J</b> 组合</span>
      <span style="color:#0CA678;"><b>⊕M</b> 匹配</span>
      <span><b>[/]</b> 同一 I</span>
    `;
    this.container.appendChild(legend);

    const hud = document.createElement('div');
    hud.className = 'graph-hud';
    hud.innerHTML = `
      <button data-act="zoom-in" title="放大">＋</button>
      <button data-act="zoom-out" title="缩小">－</button>
      <button data-act="fit" title="适应画布">适应</button>
      ${!this.readonly && this.onAutoLayout ? '<button data-act="auto" title="自动分层布局">自动布局</button><button data-act="undo" title="撤销上次布局">撤销</button>' : ''}
    `;
    hud.onclick = (e) => {
      const btn = e.target.closest('button');
      if (!btn) return;
      const a = btn.dataset.act;
      if (a === 'zoom-in') this.setZoom(this.scale * 1.2);
      else if (a === 'zoom-out') this.setZoom(this.scale / 1.2);
      else if (a === 'fit') this.fitView();
      else if (a === 'auto' && this.onAutoLayout) {
        this.pushUndo();
        this.onAutoLayout();
      } else if (a === 'undo' && this.undoStack.length) {
        this.positions = this.undoStack.pop();
        this.render();
        this._scheduleSave();
      }
    };
    this.container.appendChild(hud);

    this._bindPanZoom();
  }

  pushUndo() {
    this.undoStack.push(JSON.parse(JSON.stringify(this.positions)));
    if (this.undoStack.length > 20) this.undoStack.shift();
  }

  _bindPanZoom() {
    this.svg.addEventListener('wheel', (e) => {
      e.preventDefault();
      const factor = e.deltaY < 0 ? 1.12 : 0.89;
      this.setZoom(this.scale * factor);
    }, { passive: false });

    let panning = false;
    let sx = 0, sy = 0, ox = 0, oy = 0;
    this.svg.addEventListener('mousedown', (e) => {
      if (e.target.closest('.graph-node') || e.target.closest('.graph-edge')) return;
      panning = true;
      sx = e.clientX; sy = e.clientY; ox = this.tx; oy = this.ty;
      this.svg.classList.add('panning');
    });
    window.addEventListener('mousemove', (e) => {
      if (!panning) return;
      this.tx = ox + (e.clientX - sx);
      this.ty = oy + (e.clientY - sy);
      this._applyTransform();
    });
    window.addEventListener('mouseup', () => {
      if (!panning) return;
      panning = false;
      this.svg.classList.remove('panning');
    });
  }

  setZoom(s) {
    this.scale = Math.max(0.25, Math.min(4.0, s));
    this._applyTransform();
  }

  _applyTransform() {
    this.viewport.setAttribute('transform', `translate(${this.tx.toFixed(1)},${this.ty.toFixed(1)}) scale(${this.scale.toFixed(3)})`);
  }

  setData({ props, rels, positions, fit = false }) {
    if (props !== undefined) this.props = props;
    if (rels !== undefined) this.rels = rels;
    if (positions !== undefined) this.positions = JSON.parse(JSON.stringify(positions || {}));
    // 为缺少坐标的节点分配网格位置
    let i = 0;
    for (const p of this.props) {
      const k = String(p.item_id);
      if (!this.positions[k]) {
        this.positions[k] = { x: 80 + (i % 6) * 100, y: 70 + Math.floor(i / 6) * 100 };
      }
      i++;
    }
    this.render();
    if (fit) {
      this.fitView();
      requestAnimationFrame(() => requestAnimationFrame(() => this.fitView()));
    }
  }

  setSelection({ propId = null, relId = null, pendingPremises = null, focusPropId = undefined }) {
    this.selectedPropId = propId;
    this.selectedRelId = relId;
    if (pendingPremises !== null) this.pendingPremises = new Set(pendingPremises);
    if (focusPropId !== undefined) this.focusPropId = focusPropId;
    this.render();
  }

  toggleTypeFilter(code) {
    if (this.hiddenTypes.has(code)) this.hiddenTypes.delete(code);
    else this.hiddenTypes.add(code);
    this.render();
  }

  fitView() {
    if (!this.props.length) return;
    const rect = this.container.getBoundingClientRect();
    const cw = Math.max(300, rect.width);
    const ch = Math.max(220, rect.height);
    const xs = this.props.map((p) => this.positions[String(p.item_id)].x);
    const ys = this.props.map((p) => this.positions[String(p.item_id)].y);
    const minX = Math.min(...xs) - 56;
    const maxX = Math.max(...xs) + 56;
    const minY = Math.min(...ys) - 48;
    const maxY = Math.max(...ys) + 48;
    const bw = Math.max(120, maxX - minX);
    const bh = Math.max(120, maxY - minY);
    const topPad = 46;
    const botPad = 44;
    const availW = Math.max(120, cw - 32);
    const availH = Math.max(100, ch - topPad - botPad);
    this.scale = Math.max(0.35, Math.min(1.35, Math.min(availW / bw, availH / bh)));
    this.tx = (cw - bw * this.scale) / 2 - minX * this.scale;
    this.ty = topPad + (availH - bh * this.scale) * 0.44 - minY * this.scale;
    this._applyTransform();
  }

  _scheduleSave() {
    if (this.readonly || !this.onLayoutChange) return;
    clearTimeout(this._saveTimer);
    this._saveTimer = setTimeout(() => this.onLayoutChange(this.positions), 500);
  }

  _showTip(e, html) {
    const r = this.container.getBoundingClientRect();
    this.tip.innerHTML = html;
    this.tip.style.display = 'block';
    this.tip.style.left = Math.min(r.width - 290, Math.max(8, e.clientX - r.left + 12)) + 'px';
    this.tip.style.top = Math.max(8, e.clientY - r.top - 10) + 'px';
  }

  _hideTip() { this.tip.style.display = 'none'; }

  render() {
    this.viewport.innerHTML = '';
    const visRels = this.rels.filter((r) => !this.hiddenTypes.has(r.rel_code));
    const focusSet = new Set();
    const focusRels = new Set();
    if (this.focusPropId !== null) {
      focusSet.add(this.focusPropId);
      for (const r of visRels) {
        if ((r.premise_prop_ids || []).includes(this.focusPropId) || (r.target_type === 'PROP' && r.target_prop_id === this.focusPropId)) {
          focusRels.add(r.rel_id);
          (r.premise_prop_ids || []).forEach((id) => focusSet.add(id));
          if (r.target_prop_id) focusSet.add(r.target_prop_id);
        }
      }
    }

    const pt = (id) => {
      const c = this.positions[String(id)];
      return c ? [c.x, c.y] : null;
    };
    const anchors = new Map();

    // 1. 同一关系矩形框
    for (const r of visRels) {
      if (r.target_type !== 'NONE' && r.rel_code !== 'I') continue;
      const pts = (r.premise_prop_ids || []).map(pt).filter(Boolean);
      if (pts.length < 2) continue;
      const x0 = Math.min(...pts.map((p) => p[0])) - NW / 2 - 12;
      const y0 = Math.min(...pts.map((p) => p[1])) - NH / 2 - 12;
      const x1 = Math.max(...pts.map((p) => p[0])) + NW / 2 + 12;
      const y1 = Math.max(...pts.map((p) => p[1])) + NH / 2 + 12;
      const mx = (x0 + x1) / 2;
      const my = (y0 + y1) / 2;
      const isGhost = !!r._ghost;
      const g = svgEl('g', {
        class: `graph-edge${this.selectedRelId === r.rel_id ? ' selected' : ''}${this.focusPropId && !focusRels.has(r.rel_id) ? ' dim' : ''}`,
        style: isGhost ? 'opacity:0.58;' : null,
      });
      g.appendChild(svgEl('rect', {
        class: 'edge-main', x: x0, y: y0, width: x1 - x0, height: y1 - y0, rx: 10,
        fill: 'rgba(59,91,219,0.04)', stroke: '#495057', 'stroke-width': 1.5, 'stroke-dasharray': '5 3',
      }));
      g.appendChild(svgEl('rect', { x: mx - 9, y: y0 - 9, width: 18, height: 16, rx: 3, fill: '#fff', stroke: '#495057', 'stroke-width': 1 }));
      const t = svgEl('text', { x: mx, y: y0 + 3, 'text-anchor': 'middle', 'font-size': 11, 'font-weight': 'bold', fill: '#334155' });
      t.textContent = '/';
      g.appendChild(t);
      g.onclick = (e) => { e.stopPropagation(); if (this.onEdgeClick) this.onEdgeClick(r); };
      g.onmousemove = (e) => this._showTip(e, `<b>${esc(r.notation || r.rel_code)}</b><br/>同一关系`);
      g.onmouseleave = () => this._hideTip();
      this.viewport.appendChild(g);
      anchors.set(r.rel_id, [mx, my]);
    }

    // 2. 有向关系（按拓扑序绘制以支持 A 指向另一条关系的 anchor）
    for (const r of topoOrder(visRels)) {
      if (r.target_type === 'NONE' || r.rel_code === 'I') continue;
      const pPts = (r.premise_prop_ids || []).map(pt).filter(Boolean);
      if (!pPts.length) continue;
      let tx, ty, tMargin;
      if (r.target_type === 'PROP' && pt(r.target_prop_id)) {
        [tx, ty] = pt(r.target_prop_id);
        tMargin = 24;
      } else if (r.target_type === 'REL' && anchors.has(r.target_rel_id)) {
        [tx, ty] = anchors.get(r.target_rel_id);
        tMargin = 10;
      } else continue;

      const isGhost = !!r._ghost;
      const g = svgEl('g', {
        class: `graph-edge${this.selectedRelId === r.rel_id ? ' selected' : ''}${this.focusPropId && !focusRels.has(r.rel_id) ? ' dim' : ''}`,
        style: isGhost ? 'opacity:0.58;' : null,
      });
      if (r.rel_code === 'J' || r.rel_code === 'M' || pPts.length > 1) {
        const ax = pPts.reduce((s, p) => s + p[0], 0) / pPts.length;
        const avgY = pPts.reduce((s, p) => s + p[1], 0) / pPts.length;
        const ay = avgY + (ty - avgY) * 0.45;
        for (const [px, py] of pPts) {
          const [sx, sy] = clip(ax, ay, px, py, 21);
          const [ex, ey] = clip(px, py, ax, ay, 9);
          g.appendChild(svgEl('line', { class: 'edge-main', x1: sx, y1: sy, x2: ex, y2: ey, stroke: '#334155', 'stroke-width': 1.7 }));
          g.appendChild(svgEl('line', { class: 'edge-hit', x1: sx, y1: sy, x2: ex, y2: ey, stroke: 'transparent', 'stroke-width': 12 }));
        }
        const [ex, ey] = clip(ax, ay, tx, ty, tMargin);
        g.appendChild(svgEl('line', { class: 'edge-main', x1: ax, y1: ay, x2: ex, y2: ey, stroke: '#334155', 'stroke-width': 1.8, 'marker-end': 'url(#g-arr)' }));
        g.appendChild(svgEl('line', { class: 'edge-hit', x1: ax, y1: ay, x2: ex, y2: ey, stroke: 'transparent', 'stroke-width': 12 }));
        const col = r.rel_code === 'J' ? '#3B5BDB' : '#0CA678';
        g.appendChild(svgEl('circle', { cx: ax, cy: ay, r: 9, fill: '#fff', stroke: col, 'stroke-width': 1.8 }));
        const plus = svgEl('text', { x: ax, y: ay + 4, 'text-anchor': 'middle', 'font-size': 12, 'font-weight': 'bold', fill: col });
        plus.textContent = '+';
        const badge = svgEl('text', { x: ax + 12, y: ay - 6, 'font-size': 9, 'font-weight': 'bold', fill: col });
        badge.textContent = r.rel_code;
        g.appendChild(plus);
        g.appendChild(badge);
        anchors.set(r.rel_id, [ax, ay]);
      } else {
        const [px, py] = pPts[0];
        const [sx, sy] = clip(tx, ty, px, py, 22);
        const [ex, ey] = clip(px, py, tx, ty, tMargin);
        const isOpp = r.rel_code === 'A';
        const stroke = isOpp ? '#E03131' : '#334155';
        g.appendChild(svgEl('line', {
          class: 'edge-main', x1: sx, y1: sy, x2: ex, y2: ey, stroke,
          'stroke-width': 1.8, 'stroke-dasharray': isOpp ? '6 4' : null,
          'marker-end': isOpp ? 'url(#g-arr-red)' : 'url(#g-arr)',
        }));
        g.appendChild(svgEl('line', { class: 'edge-hit', x1: sx, y1: sy, x2: ex, y2: ey, stroke: 'transparent', 'stroke-width': 14 }));
        const mx = (sx + ex) / 2;
        const my = (sy + ey) / 2;
        if (isOpp) {
          g.appendChild(svgEl('circle', { cx: mx, cy: my, r: 5.5, fill: '#fff', stroke: '#E03131', 'stroke-width': 2 }));
        } else {
          g.appendChild(svgEl('circle', { cx: mx, cy: my, r: 5, fill: '#334155' }));
        }
        anchors.set(r.rel_id, [mx, my]);
      }
      g.onclick = (e) => { e.stopPropagation(); if (this.onEdgeClick) this.onEdgeClick(r); };
      g.onmousemove = (e) => this._showTip(e, `<b>${esc(r.notation || r.rel_code)}</b>${r.explain ? `<br/>${esc(r.explain)}` : ''}<br/><span style="color:#9CA3AF;font-size:11px;">点击选中 / 作为反对目标</span>`);
      g.onmouseleave = () => this._hideTip();
      this.viewport.appendChild(g);
    }

    // 3. 命题节点（UI5：方框内仅显示序号，颜色按一级标签）
    for (const p of this.props) {
      const c = this.positions[String(p.item_id)];
      if (!c) continue;
      const t = TONE_MAP[toneOf(p.root_code || p.label_code)] || TONE_MAP.na;
      const cls = [
        'graph-node',
        this.selectedPropId === p.item_id ? 'selected' : '',
        this.pendingPremises.has(p.item_id) ? 'pending-prem' : '',
        this.focusPropId && !focusSet.has(p.item_id) ? 'dim' : '',
      ].filter(Boolean).join(' ');
      const g = svgEl('g', { class: cls, transform: `translate(${c.x},${c.y})` });
      g.appendChild(svgEl('rect', {
        x: -NW / 2, y: -NH / 2, width: NW, height: NH, rx: 7,
        fill: t.fill, stroke: t.stroke, 'stroke-width': 2,
      }));
      const txt = svgEl('text', {
        x: 0, y: 5, 'text-anchor': 'middle', 'font-size': 14, 'font-weight': 'bold', fill: t.text,
      });
      txt.textContent = String(p.seq_no ?? '');
      g.appendChild(txt);

      let moved = false;
      g.addEventListener('mousedown', (e) => {
        if (this.readonly || e.button !== 0) return;
        e.stopPropagation();
        moved = false;
        const sx = e.clientX, sy = e.clientY;
        const ox = c.x, oy = c.y;
        const onMove = (me) => {
          const dx = (me.clientX - sx) / this.scale;
          const dy = (me.clientY - sy) / this.scale;
          if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
          if (moved) {
            c.x = Math.round(ox + dx);
            c.y = Math.round(oy + dy);
            this.render();
          }
        };
        const onUp = () => {
          window.removeEventListener('mousemove', onMove);
          window.removeEventListener('mouseup', onUp);
          if (moved) this._scheduleSave();
        };
        window.addEventListener('mousemove', onMove);
        window.addEventListener('mouseup', onUp);
      });
      g.addEventListener('click', (e) => {
        e.stopPropagation();
        if (moved) return;
        if (this.onNodeClick) this.onNodeClick(p);
      });
      g.addEventListener('mousemove', (e) => {
        this._showTip(e, `<b>[${p.seq_no}] ${esc(p.label_code)} ${esc(p.label_name)}</b><br/>${esc((p.quote || '').slice(0, 120))}`);
      });
      g.addEventListener('mouseleave', () => this._hideTip());
      this.viewport.appendChild(g);
    }
    this._applyTransform();
  }
}
