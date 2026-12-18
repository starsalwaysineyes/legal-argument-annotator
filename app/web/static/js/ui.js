/**
 * 通用 UI 工具：XSS 转义、Toast、Modal、Drawer、分栏拖拽、标签释义抽屉、在线手册。
 */
import { api, withBase } from './api.js';
import { STAGE_META } from './store.js';

export const apiUrl = withBase;

export function esc(s) {
  if (s === null || s === undefined) return '';
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function toneOf(codeOrRoot) {
  if (!codeOrRoot) return 'na';
  const c = String(codeOrRoot).toUpperCase();
  if (c.startsWith('SF')) return 'sf';
  if (c.startsWith('GF')) return 'gf';
  if (c.startsWith('SM')) return 'sm';
  if (c.startsWith('GM')) return 'gm';
  return 'na';
}

export function fmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso).slice(0, 16);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function fmtDate(iso) {
  if (!iso) return '—';
  return String(iso).slice(0, 10);
}

export function fmtBytes(b) {
  if (!b && b !== 0) return '—';
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / 1024 / 1024).toFixed(2)} MB`;
}

export function toast(message, type = 'info', duration = 3200) {
  const root = document.getElementById('toast-root');
  if (!root) return;
  const el = document.createElement('div');
  el.className = `toast-item ${type}`;
  el.textContent = message;
  root.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateY(8px)';
    el.style.transition = 'all .18s';
    setTimeout(() => el.remove(), 200);
  }, duration);
}

export function closeModal() {
  const root = document.getElementById('modal-root');
  if (root) root.innerHTML = '';
}

export function openModal({ title, bodyHtml, footHtml = '', size = '', closable = true, onMount }) {
  const root = document.getElementById('modal-root');
  root.innerHTML = `
    <div class="modal-backdrop" id="active-modal-bg">
      <div class="modal ${esc(size)}" role="dialog" aria-modal="true">
        <div class="modal-head">
          <h3>${esc(title)}</h3>
          ${closable ? '<button class="icon-btn" id="modal-close-x" title="关闭">✕</button>' : ''}
        </div>
        <div class="modal-body">${bodyHtml}</div>
        ${footHtml ? `<div class="modal-foot">${footHtml}</div>` : ''}
      </div>
    </div>
  `;
  const bg = document.getElementById('active-modal-bg');
  const closeBtn = document.getElementById('modal-close-x');
  if (closable) {
    if (closeBtn) closeBtn.onclick = closeModal;
    bg.addEventListener('click', (e) => { if (e.target === bg) closeModal(); });
  }
  if (onMount) onMount(root);
}

export function confirmModal({ title = '请确认', message, confirmText = '确定', cancelText = '取消', danger = false }) {
  return new Promise((resolve) => {
    openModal({
      title,
      bodyHtml: `<div style="line-height:1.7;color:var(--text-2);white-space:pre-line;">${esc(message)}</div>`,
      footHtml: `
        <button class="btn btn-secondary" id="cfm-no">${esc(cancelText)}</button>
        <button class="btn ${danger ? 'btn-danger' : 'btn-primary'}" id="cfm-yes">${esc(confirmText)}</button>
      `,
      onMount: (root) => {
        root.querySelector('#cfm-no').onclick = () => { closeModal(); resolve(false); };
        root.querySelector('#cfm-yes').onclick = () => { closeModal(); resolve(true); };
      },
    });
  });
}

export function closeDrawer() {
  const root = document.getElementById('drawer-root');
  if (root) root.innerHTML = '';
}

export function openDrawer({ title, bodyHtml, onMount }) {
  const root = document.getElementById('drawer-root');
  root.innerHTML = `
    <div class="drawer-backdrop" id="active-drawer-bg">
      <div class="drawer">
        <div class="drawer-head">
          <h3 style="font-size:15px;">${esc(title)}</h3>
          <button class="icon-btn" id="drawer-close-x">✕</button>
        </div>
        <div class="drawer-body">${bodyHtml}</div>
      </div>
    </div>
  `;
  const bg = document.getElementById('active-drawer-bg');
  root.querySelector('#drawer-close-x').onclick = closeDrawer;
  bg.addEventListener('click', (e) => { if (e.target === bg) closeDrawer(); });
  if (onMount) onMount(root);
}

export function stageTag(stage) {
  const m = STAGE_META[stage] || { label: stage, cls: 'plain' };
  return `<span class="tag ${m.cls}">${esc(m.label)}</span>`;
}

export function renderStepper(stage, note = '') {
  const steps = ['命题标注', '命题裁定', '关系标注', '关系裁定', '已完成'];
  const cur = (STAGE_META[stage] || { step: 0 }).step;
  let html = '<div class="steps">';
  steps.forEach((name, i) => {
    const cls = i < cur ? 'done' : (i === cur ? 'doing' : 'todo');
    const icon = i < cur ? '✓' : String(i + 1);
    html += `<div class="step ${cls}"><span class="n">${icon}</span><b>${esc(name)}</b></div>`;
    if (i < steps.length - 1) html += `<div class="line ${i < cur ? 'on' : ''}"></div>`;
  });
  if (note) html += `<span class="note">${esc(note)}</span>`;
  html += '</div>';
  return html;
}

export function renderEmpty(title, sub = '') {
  return `<div class="empty-state"><b>${esc(title)}</b>${sub ? `<span class="small">${esc(sub)}</span>` : ''}</div>`;
}

export function attachSplitter(splitterEl, leftEl, minW = 240, maxW = 720) {
  if (!splitterEl || !leftEl) return;
  let startX = 0;
  let startW = 0;
  const onMove = (e) => {
    const w = Math.max(minW, Math.min(maxW, startW + (e.clientX - startX)));
    leftEl.style.flex = `0 0 ${w}px`;
  };
  const onUp = () => {
    splitterEl.classList.remove('dragging');
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
  };
  splitterEl.addEventListener('mousedown', (e) => {
    e.preventDefault();
    startX = e.clientX;
    startW = leftEl.getBoundingClientRect().width;
    splitterEl.classList.add('dragging');
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  });
}

/**
 * 打开右侧标签释义与易混对比抽屉（支持实时搜索）。
 */
export function openLabelHelpDrawer(labels, focusCode = '') {
  const renderCard = (lb) => {
    const t = toneOf(lb.root_code || lb.code);
    return `
      <div class="pop" data-code="${esc(lb.code)}">
        <div class="h">
          <span class="tag ${t}">${esc(lb.code)}</span>
          <b>${esc(lb.name)}</b>
          <div class="right"><span class="muted small">${lb.category === 'NON_ARG' ? '非论证' : `L${lb.level}`}</span></div>
        </div>
        ${lb.definition ? `<div class="def"><b>定义：</b>${esc(lb.definition)}</div>` : ''}
        ${lb.markers ? `<div class="mk"><b>常见标志词：</b>${esc(lb.markers)}</div>` : ''}
        ${lb.pos_examples ? `<div class="eg"><b>正例：</b>${esc(lb.pos_examples)}</div>` : ''}
        ${lb.neg_examples ? `<div class="eg" style="border-left-color:var(--danger);"><b>反例：</b>${esc(lb.neg_examples)}</div>` : ''}
        ${lb.hint ? `<div class="cf"><b>辨析提示：</b>${esc(lb.hint)}</div>` : ''}
        ${lb.confused_codes ? `<div class="small muted2">易混标签：<button class="btn-ghost btn-sm cmp-btn" data-a="${esc(lb.code)}" data-b="${esc(lb.confused_codes.split(',')[0].trim())}">对比 ${esc(lb.confused_codes)}</button></div>` : ''}
      </div>
    `;
  };
  const bodyHtml = `
    <input class="inp" id="lh-search" placeholder="搜索标签代码、名称、定义或标志词…" value="${esc(focusCode)}" />
    <div id="lh-list" class="col" style="gap:10px;"></div>
  `;
  openDrawer({
    title: '标注指南 · 标签速查与易混对比',
    bodyHtml,
    onMount: (root) => {
      const inp = root.querySelector('#lh-search');
      const list = root.querySelector('#lh-list');
      const paint = (kw = '') => {
        const q = kw.trim().toLowerCase();
        const filtered = !q ? labels : labels.filter((l) =>
          l.code.toLowerCase().includes(q) ||
          l.name.toLowerCase().includes(q) ||
          (l.definition || '').toLowerCase().includes(q) ||
          (l.markers || '').toLowerCase().includes(q)
        );
        list.innerHTML = filtered.length ? filtered.map(renderCard).join('') : renderEmpty('未找到匹配标签');
        list.querySelectorAll('.cmp-btn').forEach((btn) => {
          btn.onclick = () => {
            const a = labels.find((x) => x.code === btn.dataset.a);
            const b = labels.find((x) => x.code === btn.dataset.b);
            if (!a || !b) return;
            list.innerHTML = `
              <div class="between">
                <b class="small">易混并排对比：${esc(a.code)} vs ${esc(b.code)}</b>
                <button class="btn btn-secondary btn-sm" id="lh-back">返回列表</button>
              </div>
              <div class="grid-2" style="gap:8px;">${renderCard(a)}${renderCard(b)}</div>
            `;
            list.querySelector('#lh-back').onclick = () => paint(inp.value);
          };
        });
      };
      paint(focusCode);
      inp.oninput = () => paint(inp.value);
    },
  });
}

/**
 * 将裁判理由文本按 Unicode 码点切片，渲染高亮命题/非论证成分。
 */
export function renderAnnotatedText(text, items, { selectedId = null, draftRange = null, pendingIds = [] } = {}) {
  const chars = Array.from(text || '');
  const sorted = [...(items || [])].sort((a, b) => a.char_start - b.char_start);
  const pendSet = new Set(pendingIds);
  let cursor = 0;
  const parts = [];
  const pushPlain = (from, to) => {
    if (to <= from) return;
    if (draftRange && draftRange.end > from && draftRange.start < to) {
      const ds = Math.max(from, draftRange.start);
      const de = Math.min(to, draftRange.end);
      if (ds > from) parts.push(`<span class="plain-chunk" data-s="${from}" data-e="${ds}">${esc(chars.slice(from, ds).join(''))}</span>`);
      parts.push(`<span class="tseg draft-range" data-s="${ds}" data-e="${de}">${esc(chars.slice(ds, de).join(''))}</span>`);
      if (de < to) parts.push(`<span class="plain-chunk" data-s="${de}" data-e="${to}">${esc(chars.slice(de, to).join(''))}</span>`);
    } else {
      parts.push(`<span class="plain-chunk" data-s="${from}" data-e="${to}">${esc(chars.slice(from, to).join(''))}</span>`);
    }
  };
  for (const it of sorted) {
    pushPlain(cursor, it.char_start);
    const seg = chars.slice(it.char_start, it.char_end).join('');
    const isPend = it.state === 'PENDING';
    const cls = [
      'tseg', 'marked',
      isPend ? 'pending' : `tone-${toneOf(it.root_code || it.label_code)}`,
      selectedId === it.item_id ? 'sel' : '',
      pendSet.has(it.item_id) ? 'sel' : '',
    ].filter(Boolean).join(' ');
    const numHtml = it.item_kind === 'PROP' && it.seq_no ? `<span class="num">[${it.seq_no}]</span>` : '';
    parts.push(`<span class="${cls}" data-item-id="${it.item_id}" data-s="${it.char_start}" data-e="${it.char_end}" title="${esc(isPend ? '待定性' : `${it.label_code} ${it.label_name}`)}">${numHtml}${esc(seg)}</span>`);
    cursor = it.char_end;
  }
  pushPlain(cursor, chars.length);
  return parts.join('');
}

/**
 * 从 DOM Selection 换算相对于 container 的精确 Unicode 码点偏移 [start, end)。
 */
export function getSelectionCodePointRange(container) {
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return null;
  const range = sel.getRangeAt(0);
  if (!container.contains(range.startContainer) || !container.contains(range.endContainer)) return null;

  const toCpOffset = (node, offset) => {
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    let total = 0;
    let cur;
    while ((cur = walker.nextNode())) {
      if (cur.parentElement && cur.parentElement.classList.contains('num')) {
        if (cur === node) return total;
        continue;
      }
      if (cur === node) {
        return total + Array.from(cur.nodeValue.slice(0, offset)).length;
      }
      total += Array.from(cur.nodeValue).length;
    }
    return total;
  };
  let s = toCpOffset(range.startContainer, range.startOffset);
  let e = toCpOffset(range.endContainer, range.endOffset);
  if (s > e) [s, e] = [e, s];
  if (s === e) return null;
  return { start: s, end: e };
}

export async function openDemoMailboxModal() {
  openModal({
    title: '本地模拟邮件收件箱（SMTP 沙箱）',
    size: 'lg',
    bodyHtml: '<div id="mb-body" class="col" style="gap:10px;"><div class="muted small">正在读取邮件…</div></div>',
    footHtml: '<button class="btn btn-secondary" id="mb-ref">刷新</button><button class="btn btn-primary" id="mb-ok">关闭</button>',
    onMount: (root) => {
      root.querySelector('#mb-ok').onclick = closeModal;
      const load = async () => {
        const box = root.querySelector('#mb-body');
        try {
          const r = await api.get('/api/demo/emails', { ignoreAuth: true });
          const msgs = r.messages || [];
          if (!msgs.length) {
            box.innerHTML = renderEmpty('暂无捕获邮件', '触发任务分配、催办、定稿或密码重置后会自动显示');
            return;
          }
          box.innerHTML = `<div class="small muted">共捕获 <b>${msgs.length}</b> 封邮件（不会真实发往外部邮箱）</div>` + msgs.map((m) => `
            <div class="pop">
              <div class="h"><b>${esc(m.subject)}</b><span class="small muted right">${fmtTime(m.created_at)}</span></div>
              <div class="small muted2">收件人：${esc((m.to || []).join(', '))}　|　发件人：${esc(m.from)}</div>
              <pre style="white-space:pre-wrap;font:12.5px/1.6 system-ui;margin:2px 0 0;color:var(--text);">${esc(m.body)}</pre>
            </div>
          `).join('');
        } catch (e) {
          box.innerHTML = `<div class="notice danger small">${esc(e.message)}</div>`;
        }
      };
      root.querySelector('#mb-ref').onclick = load;
      load();
    },
  });
}

export function openManualModal() {
  openModal({
    title: '在线操作手册（快速指南）',
    size: 'lg',
    bodyHtml: `
      <div class="col" style="gap:10px;font-size:13px;line-height:1.75;color:var(--text-2);">
        <div><b>1. 四阶段科研标注流程</b><br/>
        ① <b>命题标注</b>：在裁判理由中用鼠标拖选文本，右侧选择一级/二级标签或非论证成分；支持快捷键 <span class="kbd">1</span>–<span class="kbd">4</span> 选一级类、<span class="kbd">Delete</span> 删除选中条目、<span class="kbd">Esc</span> 取消。<br/>
        ② <b>命题裁定</b>：全部标注员提交后自动进入。裁定者可一键「采纳全部一致项」，分歧项可采纳、重标、舍弃或「转专家裁决」。<br/>
        ③ <b>关系标注</b>：基于已定稿命题构建论证图。支持 5 类关系：支持 <span class="kbd">S ●</span>、反对 <span class="kbd">A ○</span>（可指向命题或其他关系）、组合 <span class="kbd">J ⊕</span>、匹配 <span class="kbd">M ⊕</span>（须兼含个别与一般判断）、同一 <span class="kbd">I [/]</span>。<br/>
        ④ <b>关系裁定与导出</b>：定稿后可在「导出中心」异步打包 JSON / 两表 Excel / SVG / PNG / JPG + 指南原文件。</div>
        <div><b>2. 教学支持闭环</b><br/>
        教师可在「教学管理」维护知识点、自定义错误归因规则、制作或从定稿复制标准样例；在「学情统计」查看班级薄弱点并按阈值一键布置针对性练习。学生在「练习中心」完成两阶段练习（先命题核对、再基于标准命题练关系）并查看正式标注匿名自查报告。</div>
        <div><b>3. 离线自动保存与安全</b><br/>
        标注改动实时自动保存；断网时自动写入浏览器 IndexedDB 离线队列，恢复网络后自动按幂等键重放同步。所有写接口均受 CSRF 令牌与乐观锁保护，连续空闲 30 分钟前会自动尝试刷新队列并安全登出。</div>
      </div>
    `,
    footHtml: `<button class="btn btn-primary" id="man-ok">知道了</button>`,
    onMount: (r) => { r.querySelector('#man-ok').onclick = closeModal; },
  });
}
