/**
 * 可复用三栏关系标注工作台（正式关系标注 / 练习关系阶段 / 标准样例关系编辑 共用）。
 * 支持交互式 UI5 SVG 论证图 + 左侧只读命题列表 + 点击/表单创建 S/A/J/M/I（含 A 指向另一条关系）+ 级联删除确认。
 */
import { ArgumentGraph } from '../graph.js';
import { attachSplitter, confirmModal, esc, renderEmpty, toast, toneOf } from '../ui.js';

export function mountRelEditor(container, {
  props,
  initialRels = [],
  relTypes,
  positions = {},
  readonly = false,
  onApplyOp,      // async (op) => updatedRels
  onSaveLayout,   // async (positions)
  onAutoLayout,   // async () => positions
  onRelsChange,
}) {
  let rels = [...initialRels];
  let mode = 'S'; // 'SELECT' | 'S' | 'A' | 'J' | 'M' | 'I'
  let pendingPremises = [];
  let selectedRelId = null;
  let focusPropId = null;

  container.innerHTML = `
    <div class="workbench resizable" style="height:100%;">
      <div class="wb-left" id="re-left" style="flex:0 0 28%;">
        <div class="card">
          <div class="card-head">
            <h2>已定稿命题（${props.length}）</h2>
            <button class="btn btn-ghost btn-sm" id="re-unfocus" style="display:none;">取消聚焦</button>
          </div>
          <div class="small muted">点击命题可选为前提/结论；双击聚焦关联子图</div>
          <div class="prop-list" id="re-props"></div>
        </div>
      </div>
      <div class="splitter" id="re-sp1"></div>
      <div class="wb-right" id="re-mid" style="flex:1 1 46%;">
        <div class="card" style="gap:8px;">
          <div class="between" style="flex-wrap:wrap;gap:6px;">
            <div class="rel-tools" id="re-tools">
              ${!readonly ? `
                <button class="rel-btn on" data-mode="S">● 支持 S</button>
                <button class="rel-btn" data-mode="A" style="color:var(--danger);">○ 反对 A</button>
                <button class="rel-btn" data-mode="J" style="color:var(--primary);">⊕ 组合 J</button>
                <button class="rel-btn" data-mode="M" style="color:var(--gf);">⊕ 匹配 M</button>
                <button class="rel-btn" data-mode="I">[/] 同一 I</button>
                <button class="rel-btn" data-mode="SELECT">仅浏览</button>
              ` : '<span class="tag plain">只读论证图</span>'}
            </div>
            <div class="rel-tools" id="re-filters">
              <span class="small muted">筛选：</span>
              ${['S', 'A', 'J', 'M', 'I'].map((c) => `<button class="chip filter-chip" data-fc="${c}" title="点击隐藏/显示">${c}</button>`).join('')}
            </div>
          </div>
          <div class="hint-line" id="re-hint"></div>
          <div id="re-canvas" style="flex:1 1 auto;min-height:280px;"></div>
        </div>
      </div>
      <div class="splitter" id="re-sp2"></div>
      <div class="wb-mid" id="re-right" style="flex:0 0 26%;">
        <div class="card">
          <div class="card-head">
            <h2 id="re-rcount">关系列表（${rels.length}）</h2>
          </div>
          ${!readonly ? `
            <div class="col" style="gap:6px;background:var(--bg);padding:10px;border-radius:var(--radius-s);" id="re-builder">
              <div class="between">
                <b class="small" id="re-btitle">当前构建：支持 S</b>
                <button class="btn-ghost btn-sm" id="re-clear">清空</button>
              </div>
              <div class="small muted2" id="re-bprem">已选前提：无</div>
              <div class="row" style="gap:6px;" id="re-bacts"></div>
            </div>
          ` : ''}
          <div class="prop-list" id="re-rlist"></div>
        </div>
      </div>
    </div>
  `;

  attachSplitter(container.querySelector('#re-sp1'), container.querySelector('#re-left'), 210, 500);
  attachSplitter(container.querySelector('#re-sp2'), container.querySelector('#re-mid'), 320, 900);

  const propsEl = container.querySelector('#re-props');
  const rlistEl = container.querySelector('#re-rlist');
  const rcountEl = container.querySelector('#re-rcount');
  const hintEl = container.querySelector('#re-hint');
  const unfocusEl = container.querySelector('#re-unfocus');
  const seqOf = (id) => (props.find((p) => p.item_id === id)?.seq_no ?? '?');

  const graph = new ArgumentGraph(container.querySelector('#re-canvas'), {
    readonly,
    onNodeClick: (p) => handlePropPick(p.item_id),
    onEdgeClick: (r) => handleRelPick(r),
    onLayoutChange: (pos) => { if (onSaveLayout) onSaveLayout(pos); },
    onAutoLayout: async () => {
      if (!onAutoLayout) return;
      const pos = await onAutoLayout();
      if (pos) graph.setData({ positions: pos, fit: true });
    },
  });

  async function execOp(op) {
    try {
      const next = await onApplyOp(op);
      if (Array.isArray(next)) {
        rels = next;
        pendingPremises = [];
        selectedRelId = null;
        paintAll();
        if (onRelsChange) onRelsChange(rels);
      }
    } catch (err) {
      if (err.code === 'HAS_DEPENDENTS' && op.op === 'delete') {
        const list = (err.details?.dependent_notations || []).join('、');
        const ok = await confirmModal({
          title: '确认级联删除关系',
          message: `存在以下反对关系指向该关系：\n${list}\n\n确认将它们一并删除吗？`,
          confirmText: '全部删除',
          danger: true,
        });
        if (ok) execOp({ ...op, confirm_cascade: true });
      } else {
        toast(err.message || '操作失败', 'danger');
      }
    }
  }

  function handlePropPick(propId) {
    if (readonly || mode === 'SELECT') {
      focusPropId = focusPropId === propId ? null : propId;
      unfocusEl.style.display = focusPropId ? 'inline-flex' : 'none';
      graph.setSelection({ propId: focusPropId, focusPropId });
      paintProps();
      return;
    }
    if (mode === 'S' || mode === 'A') {
      if (pendingPremises.length === 0) {
        pendingPremises = [propId];
        paintBuilder();
        graph.setSelection({ pendingPremises });
      } else if (pendingPremises[0] === propId) {
        pendingPremises = [];
        paintBuilder();
        graph.setSelection({ pendingPremises });
      } else {
        execOp({
          op: 'create', rel_code: mode, premise_prop_ids: [pendingPremises[0]],
          target_type: 'PROP', target_prop_id: propId,
        });
      }
    } else if (mode === 'J' || mode === 'M' || mode === 'I') {
      const idx = pendingPremises.indexOf(propId);
      if (idx >= 0) pendingPremises.splice(idx, 1);
      else pendingPremises.push(propId);
      paintBuilder();
      graph.setSelection({ pendingPremises });
    }
  }

  function handleRelPick(r) {
    if (!readonly && mode === 'A' && pendingPremises.length === 1) {
      execOp({
        op: 'create', rel_code: 'A', premise_prop_ids: [pendingPremises[0]],
        target_type: 'REL', target_rel_id: r.rel_id,
      });
      return;
    }
    selectedRelId = selectedRelId === r.rel_id ? null : r.rel_id;
    graph.setSelection({ relId: selectedRelId });
    paintRels();
  }

  function paintProps() {
    propsEl.innerHTML = props.map((p) => `
      <button type="button" class="prop-row ${pendingPremises.includes(p.item_id) || focusPropId === p.item_id ? 'on' : ''}" data-pid="${p.item_id}">
        <span class="idx">#${p.seq_no}</span>
        <span class="tag ${toneOf(p.root_code || p.label_code)}">${esc(p.label_code)}</span>
        <span class="txt" title="${esc(p.quote)}">${esc(p.quote)}</span>
      </button>
    `).join('');
    propsEl.querySelectorAll('.prop-row').forEach((b) => {
      const pid = Number(b.dataset.pid);
      b.onclick = () => handlePropPick(pid);
      b.ondblclick = () => {
        focusPropId = focusPropId === pid ? null : pid;
        unfocusEl.style.display = focusPropId ? 'inline-flex' : 'none';
        graph.setSelection({ focusPropId });
      };
    });
  }

  function paintBuilder() {
    const hints = {
      S: '<b>支持 S</b>：先点 1 个前提命题，再点 1 个结论命题。',
      A: '<b>反对 A</b>：先点 1 个前提命题，再点 1 个结论命题<b>或画布/列表中的另一条关系</b>。',
      J: '<b>组合 J</b>：点选 ≥2 个前提命题，然后在右侧选择结论并点击创建。',
      M: '<b>匹配 M</b>：点选 ≥2 个前提（<b>须兼含个别与一般判断</b>），在右侧选结论创建。',
      I: '<b>同一 I</b>：点选 ≥2 个语义相同的命题，在右侧点击「创建同一关系」。',
      SELECT: '<b>浏览模式</b>：拖拽节点调整布局，点击节点/边高亮关联。',
    };
    hintEl.innerHTML = readonly ? '提示：拖拽/滚轮缩放查看论证图；点击节点聚焦关联子图。' : (hints[mode] || '');
    if (readonly) return;
    const rt = relTypes.find((x) => x.code === mode);
    container.querySelector('#re-btitle').textContent = rt ? `构建：${rt.name}（${rt.code}）` : '仅浏览模式';
    container.querySelector('#re-bprem').textContent = pendingPremises.length
      ? `已选前提：${pendingPremises.map((id) => '#' + seqOf(id)).join(', ')}`
      : '已选前提：请在图或左侧点击命题';
    const acts = container.querySelector('#re-bacts');
    if (mode === 'J' || mode === 'M') {
      acts.innerHTML = `
        <select class="inp" id="re-concl" style="padding:4px 8px;font-size:12px;">
          <option value="">选择结论命题…</option>
          ${props.map((p) => `<option value="${p.item_id}">#${p.seq_no} ${esc(p.label_code)}</option>`).join('')}
        </select>
        <button class="btn btn-primary btn-sm nowrap" id="re-create-jm" ${pendingPremises.length < 2 ? 'disabled' : ''}>创建</button>
      `;
      acts.querySelector('#re-create-jm').onclick = () => {
        const tid = Number(acts.querySelector('#re-concl').value);
        if (!tid) return toast('请选择结论命题', 'warning');
        execOp({ op: 'create', rel_code: mode, premise_prop_ids: [...pendingPremises], target_type: 'PROP', target_prop_id: tid });
      };
    } else if (mode === 'I') {
      acts.innerHTML = `<button class="btn btn-primary btn-sm btn-block" id="re-create-i" ${pendingPremises.length < 2 ? 'disabled' : ''}>创建同一关系 I</button>`;
      acts.querySelector('#re-create-i').onclick = () => {
        execOp({ op: 'create', rel_code: 'I', premise_prop_ids: [...pendingPremises], target_type: 'NONE' });
      };
    } else if (mode === 'A' && pendingPremises.length === 1) {
      acts.innerHTML = `<span class="small muted2">请点击目标命题或目标关系完成反对连线…</span>`;
    } else {
      acts.innerHTML = '';
    }
  }

  function paintRels() {
    rcountEl.textContent = `关系列表（${rels.length}）`;
    if (!rels.length) {
      rlistEl.innerHTML = renderEmpty('尚未建立关系', readonly ? '' : '点击画布或左侧命题开始连线');
      return;
    }
    const badgeCls = { S: 'info', A: 'danger', J: 'sm', M: 'gf', I: 'plain' };
    rlistEl.innerHTML = rels.map((r) => `
      <div class="rel-card ${selectedRelId === r.rel_id ? 'cur' : ''}" data-rid="${r.rel_id}" style="cursor:pointer;">
        <div class="center" style="min-width:0;">
          <span class="tag ${badgeCls[r.rel_code] || 'plain'}">${esc(r.rel_code)}</span>
          <span class="t mono" style="overflow:hidden;text-overflow:ellipsis;">${esc(r.notation || r.rel_code)}</span>
        </div>
        ${!readonly ? `<button class="btn-ghost btn-sm del-rel" data-rid="${r.rel_id}" style="color:var(--danger);padding:2px 6px;">删除</button>` : ''}
      </div>
    `).join('');
    rlistEl.querySelectorAll('.rel-card').forEach((el) => {
      const rid = Number(el.dataset.rid);
      el.onclick = () => {
        const r = rels.find((x) => x.rel_id === rid);
        if (r) handleRelPick(r);
      };
    });
    rlistEl.querySelectorAll('.del-rel').forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        execOp({ op: 'delete', rel_id: Number(b.dataset.rid) });
      };
    });
  }

  function paintAll() {
    paintProps();
    paintBuilder();
    paintRels();
    graph.setData({ props, rels, fit: false });
    graph.setSelection({ relId: selectedRelId, pendingPremises, focusPropId });
  }

  container.querySelectorAll('#re-tools .rel-btn').forEach((b) => {
    b.onclick = () => {
      mode = b.dataset.mode;
      pendingPremises = [];
      container.querySelectorAll('#re-tools .rel-btn').forEach((x) => x.classList.toggle('on', x === b));
      paintBuilder();
      graph.setSelection({ pendingPremises });
    };
  });
  container.querySelectorAll('.filter-chip').forEach((ch) => {
    ch.onclick = () => {
      ch.classList.toggle('muted');
      ch.style.opacity = ch.style.opacity === '0.4' ? '1' : '0.4';
      graph.toggleTypeFilter(ch.dataset.fc);
    };
  });
  const clearBtn = container.querySelector('#re-clear');
  if (clearBtn) clearBtn.onclick = () => { pendingPremises = []; paintBuilder(); graph.setSelection({ pendingPremises }); };
  unfocusEl.onclick = () => { focusPropId = null; unfocusEl.style.display = 'none'; graph.setSelection({ focusPropId: null }); paintProps(); };

  graph.setData({ props, rels, positions, fit: true });
  paintAll();
  return { getRels: () => rels };
}
