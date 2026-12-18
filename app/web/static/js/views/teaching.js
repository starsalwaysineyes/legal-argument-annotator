/**
 * 教学资源管理：标准样例（制作/从定稿复制/在线编辑/发布下架）与知识点/错误归因规则（UC15 / UC16）。
 */
import { api } from '../api.js';
import { closeModal, esc, fmtDate, openModal, renderEmpty, toast } from '../ui.js';
import { mountPropEditor } from './prop_editor.js';
import { mountRelEditor } from './rel_editor.js';

export async function renderTeaching(ctx) {
  ctx.setHeader(
    '教学资源管理',
    '维护标准答案样例（支持从定稿任务直接复制）与知识点错误归因规则',
    `
      <button class="btn btn-secondary btn-sm" id="tch-new-kp">新建知识点</button>
      <button class="btn btn-primary btn-sm" id="tch-new-std">新建 / 复制标准样例</button>
    `
  );
  const [sRes, kRes] = await Promise.all([api.get('/api/samples'), api.get('/api/kps')]);
  const samples = sRes.items || [];
  const kps = kRes.items || [];
  const rules = kRes.rules || [];
  const stTag = { DRAFT: ['plain', '草稿'], PUBLISHED: ['success', '已发布'], OFF: ['warning', '已下架'] };

  ctx.body.innerHTML = `
    <div class="card">
      <div class="card-head"><h2>标准答案样例库（${samples.length}）</h2></div>
      ${samples.length ? `
        <div class="tbl-wrap">
          <table class="data">
            <thead><tr><th>案号 / 标题</th><th>指南</th><th>难度</th><th>命题 / 关系</th><th>状态</th><th>发布时间</th><th>操作</th></tr></thead>
            <tbody>
              ${samples.map((s) => {
                const t = stTag[s.status] || ['plain', s.status];
                return `<tr>
                  <td><b>${esc(s.case_no)}</b><div class="small muted">${esc(s.title)}</div></td>
                  <td><span class="tag plain">${esc(s.version_no)}</span></td>
                  <td><span class="tag info">${esc(s.difficulty)}</span></td>
                  <td class="small">${s.prop_cnt} / ${s.rel_cnt}</td>
                  <td><span class="tag ${t[0]}">${t[1]}</span></td>
                  <td class="small muted">${fmtDate(s.published_at)}</td>
                  <td class="nowrap">
                    <a class="btn btn-secondary btn-sm" href="#sample/${s.std_id}">编辑答案</a>
                    ${s.status !== 'PUBLISHED' ? `<button class="btn btn-primary btn-sm std-act" data-id="${s.std_id}" data-act="publish">发布</button>` : `<button class="btn btn-secondary btn-sm std-act" data-id="${s.std_id}" data-act="off">下架</button>`}
                  </td>
                </tr>`;
              }).join('')}
            </tbody>
          </table>
        </div>
      ` : renderEmpty('暂无标准样例')}
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h2>知识点体系（${kps.length}）</h2></div>
        <div class="tbl-wrap" style="max-height:360px;">
          <table class="data">
            <thead><tr><th class="nowrap">代码</th><th>名称</th><th class="nowrap">模块</th><th class="nowrap">默认映射</th></tr></thead>
            <tbody>
              ${kps.map((k) => `<tr>
                <td class="mono nowrap">${esc(k.kp_code)}</td>
                <td><b>${esc(k.name)}</b><div class="small muted">${esc(k.description || '')}</div></td>
                <td class="nowrap"><span class="tag plain">${esc(k.module)}</span></td>
                <td class="mono small nowrap">${esc(k.default_label_code || k.default_rel_code || '—')}</td>
              </tr>`).join('')}
            </tbody>
          </table>
        </div>
      </div>
      <div class="card">
        <div class="card-head">
          <h2>自定义错误归因规则（${rules.length}）</h2>
          <button class="btn btn-secondary btn-sm" id="tch-new-rule">新增规则</button>
        </div>
        <div class="small muted">评判差异优先匹配本表 <span class="mono">error_key</span>，未命中则回退到标签/关系默认知识点。</div>
        <div class="tbl-wrap" style="max-height:320px;">
          <table class="data">
            <thead><tr><th>错误键（error_key）</th><th>归因知识点</th><th></th></tr></thead>
            <tbody>
              ${rules.map((r) => `<tr>
                <td class="mono small">${esc(r.error_key)}<div class="muted">${esc(r.description)}</div></td>
                <td><b>${esc(r.kp_name)}</b></td>
                <td><button class="btn-ghost btn-sm del-rule" data-key="${esc(r.error_key)}" style="color:var(--danger);">删</button></td>
              </tr>`).join('')}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  ctx.body.querySelectorAll('.std-act').forEach((b) => {
    b.onclick = async () => {
      try { await api.post(`/api/samples/${b.dataset.id}/${b.dataset.act}`, {}); toast('操作成功', 'success'); ctx.reload(); }
      catch (e) { toast(e.message, 'danger'); }
    };
  });
  ctx.body.querySelectorAll('.del-rule').forEach((b) => {
    b.onclick = async () => {
      await api.delete(`/api/kps/rules/${encodeURIComponent(b.dataset.key)}`);
      toast('规则已删除', 'info');
      ctx.reload();
    };
  });

  document.getElementById('tch-new-std').onclick = async () => {
    const [cRes, gRes, qRes] = await Promise.all([api.get('/api/cases?page_size=100'), api.get('/api/guides'), api.get('/api/adjudication/queue')]);
    const doneTcs = (qRes.items || []).filter((x) => x.stage === 'COMPLETED');
    openModal({
      title: '新建或从定稿复制标准样例',
      bodyHtml: `
        <div class="field">
          <label>方式 A：直接从已定稿任务文书复制（可选）</label>
          <select class="inp" id="ns-tc">
            <option value="">不复制，从空白文书新建…</option>
            ${doneTcs.map((x) => `<option value="${x.tc_id}">${esc(x.case_no)} · ${esc(x.title)}（${esc(x.version_no)}）</option>`).join('')}
          </select>
        </div>
        <div class="divider"></div>
        <div class="field-row">
          <div class="field"><label>选择文书</label><select class="inp" id="ns-case">${(cRes.items || []).map((c) => `<option value="${c.case_id}">${esc(c.case_no)} ${esc(c.title)}</option>`).join('')}</select></div>
          <div class="field"><label>指南版本</label><select class="inp" id="ns-gd">${(gRes.items || []).filter((g) => g.status === 'CURRENT' || g.status === 'PUBLISHED').map((g) => `<option value="${g.version_id}">${esc(g.version_no)}</option>`).join('')}</select></div>
        </div>
        <div class="field-row">
          <div class="field"><label>难度</label><select class="inp" id="ns-diff"><option value="EASY">EASY 入门</option><option value="MEDIUM" selected>MEDIUM 中等</option><option value="HARD">HARD 进阶</option></select></div>
          <div class="field"><label>样例说明</label><input class="inp" id="ns-note" placeholder="训练重点…" /></div>
        </div>
      `,
      footHtml: `<button class="btn btn-secondary" id="ns-no">取消</button><button class="btn btn-primary" id="ns-ok">创建并编辑</button>`,
      onMount: (m) => {
        m.querySelector('#ns-no').onclick = closeModal;
        m.querySelector('#ns-ok').onclick = async () => {
          const fromTc = m.querySelector('#ns-tc').value;
          try {
            const r = await api.post('/api/samples', {
              from_tc_id: fromTc ? Number(fromTc) : null,
              case_id: Number(m.querySelector('#ns-case').value),
              version_id: Number(m.querySelector('#ns-gd').value),
              difficulty: m.querySelector('#ns-diff').value,
              note: m.querySelector('#ns-note').value,
            });
            toast('标准样例已创建', 'success');
            closeModal();
            location.hash = `#sample/${r.sample.std_id}`;
          } catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };

  document.getElementById('tch-new-kp').onclick = () => {
    openModal({
      title: '新建自定义知识点',
      bodyHtml: `
        <div class="field-row">
          <div class="field"><label>代码</label><input class="inp" id="nk-code" placeholder="如 KP-C4" /></div>
          <div class="field"><label>模块</label><select class="inp" id="nk-mod"><option value="CUSTOM">CUSTOM 自定义</option><option value="PROP">PROP 命题</option><option value="REL">REL 关系</option></select></div>
        </div>
        <div class="field"><label>名称</label><input class="inp" id="nk-name" placeholder="如：反对关系的嵌套方向" /></div>
        <div class="field"><label>说明</label><textarea class="inp" id="nk-desc" rows="3"></textarea></div>
      `,
      footHtml: `<button class="btn btn-secondary" id="nk-no">取消</button><button class="btn btn-primary" id="nk-ok">保存</button>`,
      onMount: (m) => {
        m.querySelector('#nk-no').onclick = closeModal;
        m.querySelector('#nk-ok').onclick = async () => {
          try {
            await api.post('/api/kps', { kp_code: m.querySelector('#nk-code').value, name: m.querySelector('#nk-name').value, module: m.querySelector('#nk-mod').value, description: m.querySelector('#nk-desc').value });
            toast('知识点已创建', 'success'); closeModal(); ctx.reload();
          } catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };

  document.getElementById('tch-new-rule').onclick = () => {
    openModal({
      title: '新增错误归因规则',
      bodyHtml: `
        <div class="field"><label>错误键（如 PROP:LABEL_DIFF:GM-I:GM-L）</label><input class="inp" id="nr-key" /></div>
        <div class="field"><label>目标知识点</label><select class="inp" id="nr-kp">${kps.map((k) => `<option value="${k.kp_id}">${esc(k.kp_code)} ${esc(k.name)}</option>`).join('')}</select></div>
        <div class="field"><label>说明</label><input class="inp" id="nr-desc" /></div>
      `,
      footHtml: `<button class="btn btn-secondary" id="nr-no">取消</button><button class="btn btn-primary" id="nr-ok">保存</button>`,
      onMount: (m) => {
        m.querySelector('#nr-no').onclick = closeModal;
        m.querySelector('#nr-ok').onclick = async () => {
          try {
            await api.post('/api/kps/rules', { error_key: m.querySelector('#nr-key').value, kp_id: Number(m.querySelector('#nr-kp').value), description: m.querySelector('#nr-desc').value });
            toast('规则已保存', 'success'); closeModal(); ctx.reload();
          } catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };
}

export async function renderSampleEditor(ctx, stdId) {
  ctx.setHeader('标准样例编辑', '正在加载…', '', { noPad: true });
  let data = await api.get(`/api/samples/${stdId}`);
  let tab = 'PROP';
  let cleanup = null;

  const paint = () => {
    if (cleanup) { cleanup(); cleanup = null; }
    const s = data.sample;
    ctx.setHeader(
      `标准样例 · ${s.case_no}`,
      `指南 ${s.version_no} · 难度 ${s.difficulty} · 状态 ${s.status}`,
      `
        <div class="seg">
          <button class="${tab === 'PROP' ? 'on' : ''}" id="se-t-prop">标准命题（${data.props.length}）</button>
          <button class="${tab === 'REL' ? 'on' : ''}" id="se-t-rel">标准关系（${data.rels.length}）</button>
        </div>
        ${s.status !== 'PUBLISHED' ? '<button class="btn btn-primary btn-sm" id="se-pub">发布样例</button>' : ''}
        <a class="btn btn-secondary btn-sm" href="#teaching">返回</a>
      `,
      { noPad: true }
    );
    document.getElementById('se-t-prop').onclick = () => { tab = 'PROP'; paint(); };
    document.getElementById('se-t-rel').onclick = async () => { data = await api.get(`/api/samples/${stdId}`); tab = 'REL'; paint(); };
    const pub = document.getElementById('se-pub');
    if (pub) pub.onclick = async () => {
      try { data = await api.post(`/api/samples/${stdId}/publish`, {}); toast('标准样例已发布并建立知识点索引', 'success'); paint(); }
      catch (e) { toast(e.message, 'danger'); }
    };
    ctx.body.innerHTML = '<div id="se-wb" style="flex:1;min-height:0;"></div>';
    if (tab === 'PROP') {
      const ed = mountPropEditor(ctx.body.querySelector('#se-wb'), {
        reasoningText: s.reasoning_text,
        labels: data.labels,
        initialItems: data.items,
        allowPending: false,
        allowExplain: true,
        onApplyOp: async (op) => {
          const r = await api.patch(`/api/samples/${stdId}/props`, { ops: [op] });
          data.items = r.items;
          data.props = r.items.filter((x) => x.item_kind === 'PROP');
          return r.items;
        },
      });
      cleanup = ed.destroy;
    } else {
      mountRelEditor(ctx.body.querySelector('#se-wb'), {
        props: data.props,
        initialRels: data.rels,
        relTypes: data.rel_types,
        positions: data.positions,
        onApplyOp: async (op) => {
          const r = await api.patch(`/api/samples/${stdId}/rels`, { ops: [op] });
          data.rels = r.rels;
          return r.rels;
        },
        onAutoLayout: async () => (await api.post(`/api/graph/auto-layout/STD/${stdId}`, {})).positions,
      });
    }
  };
  paint();
  return () => { if (cleanup) cleanup(); };
}
