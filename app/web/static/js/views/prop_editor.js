/**
 * 可复用三栏命题标注工作台（正式命题标注 / 练习命题阶段 / 标准样例编辑 共用）。
 * 支持 Unicode 码点拖选、一级/二级标签、非论证成分、待定性、释义抽屉、可拖拽分栏、快捷键 1-4/Delete/Esc。
 */
import {
  attachSplitter,
  esc,
  getSelectionCodePointRange,
  openLabelHelpDrawer,
  renderAnnotatedText,
  renderEmpty,
  toast,
  toneOf,
} from '../ui.js';

export function mountPropEditor(container, {
  reasoningText,
  fullText = '',
  labels,
  initialItems = [],
  readonly = false,
  allowPending = true,
  allowExplain = false,
  pendingIds = [],
  onApplyOp,      // async (op) => updatedItems
  onItemsChange,
}) {
  let items = [...initialItems];
  const firstPending = (!readonly && allowPending) ? items.find((x) => x.state === 'PENDING') : null;
  let selectedId = firstPending ? firstPending.item_id : null;
  let draftRange = null; // { start, end, quote }
  let activeTab = 'reasoning';
  let activeL1 = null;
  let activeKindTab = 'PROP'; // PROP | NON_ARG
  let filterPending = false;
  const chars = Array.from(reasoningText || '');

  const propLabels = labels.filter((l) => l.category === 'PROP');
  const l1Labels = propLabels.filter((l) => !l.parent_id);
  const childrenOf = (pid) => propLabels.filter((l) => l.parent_id === pid);
  const naLabels = labels.filter((l) => l.category === 'NON_ARG');

  container.innerHTML = `
    <div class="workbench resizable" style="height:100%;">
      <div class="wb-left" id="pe-left" style="flex:0 0 42%;">
        <div class="card">
          <div class="card-head">
            <div class="tabs">
              <button class="on" data-tab="reasoning">裁判理由（拖选标注）</button>
              ${fullText ? '<button data-tab="full">完整全文（只读）</button>' : ''}
            </div>
            <div class="right">
              <button class="btn btn-ghost btn-sm" id="pe-help">指南速查</button>
            </div>
          </div>
          <div class="marks-legend">
            <span><i class="swatch" style="background:var(--sf-weak);border:1px solid var(--sf);"></i>SF 个别事实</span>
            <span><i class="swatch" style="background:var(--gf-weak);border:1px solid var(--gf);"></i>GF 一般事实</span>
            <span><i class="swatch" style="background:var(--sm-weak);border:1px solid var(--sm);"></i>SM 个别规范</span>
            <span><i class="swatch" style="background:var(--gm-weak);border:1px solid var(--gm);"></i>GM 一般规范</span>
            <span><i class="swatch" style="background:var(--na-weak);border:1px solid var(--na);"></i>非论证成分</span>
          </div>
          <div class="divider"></div>
          <div class="doc-text selectable" id="pe-doc"></div>
        </div>
      </div>
      <div class="splitter" id="pe-sp1"></div>
      <div class="wb-mid" id="pe-mid" style="flex:0 0 26%;">
        <div class="card">
          <div class="col" style="gap:6px;flex:0 0 auto;">
            <div class="between" style="gap:6px;">
              <h2 id="pe-count" style="font-size:15px;font-weight:700;white-space:nowrap;">条目列表</h2>
              <span class="tag warning" id="pe-pend-tag" style="display:none;font-size:11px;padding:1px 7px;">待定 0</span>
            </div>
            ${allowPending ? `
              <div class="between" style="gap:8px;min-height:24px;">
                <button class="btn btn-ghost btn-sm nowrap" id="pe-jump-pend" style="display:none;color:var(--warning);padding:2px 6px;margin-left:-6px;">↗ 定位待定</button>
                <span id="pe-jump-spacer" style="display:none;"></span>
                <label class="small center muted2 nowrap" style="cursor:pointer;margin-left:auto;gap:5px;"><input type="checkbox" id="pe-fp" />仅看待定</label>
              </div>
            ` : ''}
          </div>
          <div class="prop-list" id="pe-list"></div>
        </div>
      </div>
      <div class="splitter" id="pe-sp2"></div>
      <div class="wb-right" id="pe-right">
        <div class="card scroll" id="pe-panel"></div>
      </div>
    </div>
  `;

  attachSplitter(container.querySelector('#pe-sp1'), container.querySelector('#pe-left'), 280, 760);
  attachSplitter(container.querySelector('#pe-sp2'), container.querySelector('#pe-mid'), 200, 480);

  const docEl = container.querySelector('#pe-doc');
  const listEl = container.querySelector('#pe-list');
  const countEl = container.querySelector('#pe-count');
  const panelEl = container.querySelector('#pe-panel');

  container.querySelector('#pe-help').onclick = () => openLabelHelpDrawer(labels);
  container.querySelectorAll('.tabs button').forEach((b) => {
    b.onclick = () => {
      activeTab = b.dataset.tab;
      container.querySelectorAll('.tabs button').forEach((x) => x.classList.toggle('on', x === b));
      paintDoc();
    };
  });
  const fpEl = container.querySelector('#pe-fp');
  if (fpEl) fpEl.onchange = () => { filterPending = fpEl.checked; paintList(); };

  function paintDoc() {
    if (activeTab === 'full') {
      docEl.classList.remove('selectable');
      docEl.innerHTML = `<div style="white-space:pre-wrap;color:var(--text-2);">${esc(fullText)}</div>`;
      return;
    }
    docEl.classList.add('selectable');
    docEl.innerHTML = renderAnnotatedText(reasoningText, items, { selectedId, draftRange, pendingIds });
    docEl.querySelectorAll('.tseg.marked').forEach((el) => {
      el.onclick = (e) => {
        e.stopPropagation();
        const id = Number(el.dataset.itemId);
        selectItem(id);
      };
    });
  }

  function paintList() {
    const props = items.filter((x) => x.item_kind === 'PROP');
    const nas = items.filter((x) => x.item_kind === 'NON_ARG');
    const pend = props.filter((x) => x.state === 'PENDING').length;
    countEl.textContent = `命题 ${props.length} · 非论证 ${nas.length}`;
    const ptag = container.querySelector('#pe-pend-tag');
    if (ptag) {
      ptag.style.display = pend > 0 ? 'inline-flex' : 'none';
      ptag.textContent = `待定 ${pend}`;
    }
    const jp = container.querySelector('#pe-jump-pend');
    if (jp) {
      jp.style.display = pend > 0 ? 'inline-flex' : 'none';
      jp.onclick = () => {
        const p = items.find((x) => x.state === 'PENDING');
        if (p) {
          selectItem(p.item_id);
          docEl.querySelector(`.tseg[data-item-id="${p.item_id}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
      };
    }
    const shown = filterPending ? items.filter((x) => x.state === 'PENDING') : items;
    if (!shown.length) {
      listEl.innerHTML = renderEmpty('尚无标注条目', readonly ? '当前为只读视图' : '请在左侧用鼠标拖选裁判理由文本');
      return;
    }
    listEl.innerHTML = shown.map((it) => {
      const isPend = it.state === 'PENDING';
      const badge = isPend
        ? '<span class="tag warning">待定性</span>'
        : `<span class="tag ${toneOf(it.root_code || it.label_code)}">${esc(it.label_code)}</span>`;
      const idx = it.item_kind === 'PROP' ? `#${it.seq_no}` : 'NA';
      return `
        <button type="button" class="prop-row ${selectedId === it.item_id ? 'on' : ''}" data-id="${it.item_id}">
          <span class="idx">${idx}</span>
          ${badge}
          <span class="txt">${esc(it.quote)}</span>
        </button>
      `;
    }).join('');
    listEl.querySelectorAll('.prop-row').forEach((b) => {
      b.onclick = () => {
        selectItem(Number(b.dataset.id));
        const seg = docEl.querySelector(`.tseg[data-item-id="${b.dataset.id}"]`);
        if (seg) seg.scrollIntoView({ behavior: 'smooth', block: 'center' });
      };
    });
  }

  async function execOp(op) {
    try {
      const next = await onApplyOp(op);
      if (Array.isArray(next)) {
        items = next;
        if (op.op === 'create') {
          draftRange = null;
          const created = items.find((x) => x.char_start === op.char_start && x.char_end === op.char_end);
          if (created) selectedId = created.item_id;
        } else if (op.op === 'delete') {
          selectedId = null;
        }
        pendingIds = [];
        paintAll();
        if (onItemsChange) onItemsChange(items);
      }
    } catch (err) {
      toast(err.message || '操作失败', 'danger');
    }
  }

  function paintPanel() {
    const sel = selectedId ? items.find((x) => x.item_id === selectedId) : null;
    if (!sel && !draftRange) {
      panelEl.innerHTML = `
        <div class="card-head"><h2>定性面板</h2></div>
        ${renderEmpty(
          readonly ? '点击左侧高亮片段查看详情' : '在左侧拖选裁判理由文本开始标注',
          readonly ? '当前文书已锁定，不可编辑' : '支持快捷键 1-4 快速选一级类，Delete 删除，Esc 取消'
        )}
        <div class="page-note">
          <b>快捷键与提示</b>
          · 选中片段后按 <span class="kbd">1</span> SF / <span class="kbd">2</span> GF / <span class="kbd">3</span> SM / <span class="kbd">4</span> GM<br/>
          · 存在二级标签的大类（SM / GM）须选至最细层级（BR5）<br/>
          · 非论证成分不编号、不参与关系标注（BR4）
        </div>
      `;
      return;
    }

    const quote = sel ? sel.quote : draftRange.quote;
    const rangeStr = sel ? `[${sel.char_start}, ${sel.char_end})` : `[${draftRange.start}, ${draftRange.end})`;
    const title = sel
      ? (sel.item_kind === 'PROP' ? `已选中：命题 #${sel.seq_no}` : '已选中：非论证成分')
      : '新建选区（尚未保存）';

    const curLabel = sel && sel.label_id ? labels.find((l) => l.label_id === sel.label_id) : null;
    if (sel && !activeL1 && curLabel && curLabel.category === 'PROP') {
      activeL1 = curLabel.parent_id || curLabel.label_id;
    }

    const l1Html = l1Labels.map((l, idx) => {
      const t = toneOf(l.code);
      const isOn = activeL1 === l.label_id || (curLabel && (curLabel.label_id === l.label_id || curLabel.parent_id === l.label_id));
      return `
        <button type="button" class="opt ${isOn ? 'on ' + t : ''}" data-l1="${l.label_id}" ${readonly ? 'disabled' : ''}>
          <span class="dot" style="background:var(--${t});"></span>
          <span><b>${esc(l.code)}</b> ${esc(l.name)}</span>
          <span class="muted small" style="margin-left:auto;">${idx + 1}</span>
          <span class="q help-q" data-code="${esc(l.code)}" title="查看释义">?</span>
        </button>
      `;
    }).join('');

    const l2List = activeL1 ? childrenOf(activeL1) : [];
    const l2Html = l2List.length ? `
      <div class="field">
        <label>二级细类（必选至最细层级）</label>
        <div class="opt-grid one">
          ${l2List.map((l) => {
            const t = toneOf(l.root_code || l.code);
            const isOn = curLabel && curLabel.label_id === l.label_id;
            return `
              <button type="button" class="opt ${isOn ? 'on ' + t : ''}" data-leaf="${l.label_id}" ${readonly ? 'disabled' : ''}>
                <span class="dot" style="background:var(--${t});"></span>
                <span><b>${esc(l.code)}</b> ${esc(l.name)}</span>
                <span class="q help-q" data-code="${esc(l.code)}" title="查看释义">?</span>
              </button>
            `;
          }).join('')}
        </div>
      </div>
    ` : '';

    const naHtml = naLabels.map((l) => {
      const isOn = curLabel && curLabel.label_id === l.label_id;
      return `
        <button type="button" class="opt ${isOn ? 'on na' : ''}" data-na="${l.label_id}" ${readonly ? 'disabled' : ''}>
          <span class="dot" style="background:var(--na);"></span>
          <span><b>${esc(l.code)}</b> ${esc(l.name)}</span>
          <span class="q help-q" data-code="${esc(l.code)}" title="查看释义">?</span>
        </button>
      `;
    }).join('');

    panelEl.innerHTML = `
      <div class="card-head">
        <h2>${esc(title)}</h2>
        ${!readonly && sel ? '<button class="btn btn-danger btn-sm" id="pe-del">删除</button>' : ''}
        ${draftRange ? '<button class="btn btn-secondary btn-sm" id="pe-cancel">取消</button>' : ''}
      </div>
      <div class="sel-box">
        <div class="between"><span class="h">选中原文</span><span class="mono muted">${rangeStr}</span></div>
        <div class="q">${esc(quote)}</div>
      </div>
      <div class="seg" style="width:100%;">
        <button style="flex:1;" class="${activeKindTab === 'PROP' ? 'on' : ''}" data-kt="PROP">论证命题</button>
        <button style="flex:1;" class="${activeKindTab === 'NON_ARG' ? 'on' : ''}" data-kt="NON_ARG">非论证成分</button>
      </div>
      ${activeKindTab === 'PROP' ? `
        <div class="field">
          <label>一级标签</label>
          <div class="opt-grid one">${l1Html}</div>
        </div>
        ${l2Html}
        ${allowPending && !readonly ? `<button class="btn btn-secondary btn-block" id="pe-pending">暂标为「待定性」</button>` : ''}
      ` : `
        <div class="field">
          <label>非论证成分类型（不编号）</label>
          <div class="opt-grid one">${naHtml}</div>
        </div>
      `}
      ${allowExplain && sel && !readonly ? `
        <div class="field">
          <label>教学解析说明（可选）</label>
          <textarea class="inp" id="pe-explain" rows="3" placeholder="说明为何标为此类标签…">${esc(sel.explain || '')}</textarea>
          <button class="btn btn-secondary btn-sm" id="pe-save-exp" style="align-self:flex-end;">保存解析</button>
        </div>
      ` : ''}
      ${curLabel ? `
        <div class="pop">
          <div class="h"><b>${esc(curLabel.code)} ${esc(curLabel.name)}</b></div>
          ${curLabel.definition ? `<div class="def">${esc(curLabel.definition)}</div>` : ''}
          ${curLabel.hint ? `<div class="cf">${esc(curLabel.hint)}</div>` : ''}
        </div>
      ` : ''}
    `;

    panelEl.querySelectorAll('.help-q').forEach((q) => {
      q.onclick = (e) => { e.stopPropagation(); openLabelHelpDrawer(labels, q.dataset.code); };
    });
    panelEl.querySelectorAll('[data-kt]').forEach((b) => {
      b.onclick = () => { activeKindTab = b.dataset.kt; paintPanel(); };
    });
    const cancelBtn = panelEl.querySelector('#pe-cancel');
    if (cancelBtn) cancelBtn.onclick = () => { draftRange = null; paintAll(); };
    const delBtn = panelEl.querySelector('#pe-del');
    if (delBtn && sel) delBtn.onclick = () => execOp({ op: 'delete', item_id: sel.item_id });
    const pendBtn = panelEl.querySelector('#pe-pending');
    if (pendBtn) {
      pendBtn.onclick = () => {
        if (sel) execOp({ op: 'set_label', item_id: sel.item_id, item_kind: 'PROP', state: 'PENDING', label_id: null });
        else execOp({ op: 'create', item_kind: 'PROP', char_start: draftRange.start, char_end: draftRange.end, state: 'PENDING', label_id: null });
      };
    }
    const pickLabel = (itemKind, labelId) => {
      if (sel) execOp({ op: 'set_label', item_id: sel.item_id, item_kind: itemKind, state: 'LABELED', label_id: labelId });
      else execOp({ op: 'create', item_kind: itemKind, char_start: draftRange.start, char_end: draftRange.end, state: 'LABELED', label_id: labelId });
    };
    panelEl.querySelectorAll('[data-l1]').forEach((b) => {
      b.onclick = () => {
        const lid = Number(b.dataset.l1);
        const lb = labels.find((x) => x.label_id === lid);
        activeL1 = lid;
        if (lb && lb.is_leaf) pickLabel('PROP', lid);
        else paintPanel();
      };
    });
    panelEl.querySelectorAll('[data-leaf]').forEach((b) => {
      b.onclick = () => pickLabel('PROP', Number(b.dataset.leaf));
    });
    panelEl.querySelectorAll('[data-na]').forEach((b) => {
      b.onclick = () => pickLabel('NON_ARG', Number(b.dataset.na));
    });
    const expBtn = panelEl.querySelector('#pe-save-exp');
    if (expBtn && sel) {
      expBtn.onclick = async () => {
        await execOp({ op: 'update', item_id: sel.item_id, label_id: sel.label_id, explain: panelEl.querySelector('#pe-explain').value });
        toast('解析已保存', 'success');
      };
    }
  }

  function selectItem(id) {
    selectedId = id;
    draftRange = null;
    const sel = items.find((x) => x.item_id === id);
    if (sel) {
      activeKindTab = sel.item_kind;
      const lb = labels.find((l) => l.label_id === sel.label_id);
      activeL1 = lb && lb.category === 'PROP' ? (lb.parent_id || lb.label_id) : null;
    }
    paintAll();
  }

  function paintAll() { paintDoc(); paintList(); paintPanel(); }

  if (!readonly) {
    docEl.addEventListener('mouseup', () => {
      if (activeTab !== 'reasoning') return;
      const r = getSelectionCodePointRange(docEl);
      if (!r) return;
      const quote = chars.slice(r.start, r.end).join('');
      if (!quote.trim()) return;
      // 忽略完全落在已有片段内的短点击
      selectedId = null;
      draftRange = { start: r.start, end: r.end, quote };
      activeKindTab = 'PROP';
      activeL1 = null;
      window.getSelection().removeAllRanges();
      paintAll();
    });
  }

  const onKeyDown = (e) => {
    if (readonly) return;
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
    if (e.key === 'Escape') {
      selectedId = null; draftRange = null; paintAll();
    } else if ((e.key === 'Delete' || e.key === 'Backspace') && selectedId) {
      e.preventDefault();
      execOp({ op: 'delete', item_id: selectedId });
    } else if (['1', '2', '3', '4'].includes(e.key) && (selectedId || draftRange)) {
      const idx = Number(e.key) - 1;
      const lb = l1Labels[idx];
      if (!lb) return;
      activeKindTab = 'PROP';
      activeL1 = lb.label_id;
      const sel = selectedId ? items.find((x) => x.item_id === selectedId) : null;
      if (lb.is_leaf) {
        if (sel) execOp({ op: 'set_label', item_id: sel.item_id, item_kind: 'PROP', state: 'LABELED', label_id: lb.label_id });
        else execOp({ op: 'create', item_kind: 'PROP', char_start: draftRange.start, char_end: draftRange.end, state: 'LABELED', label_id: lb.label_id });
      } else {
        paintPanel();
      }
    }
  };
  window.addEventListener('keydown', onKeyDown);

  paintAll();
  return {
    getItems: () => items,
    setPendingIds: (ids) => { pendingIds = ids || []; paintDoc(); },
    destroy: () => window.removeEventListener('keydown', onKeyDown),
  };
}
