/**
 * 标注指南版本列表、导入解析预览、学习阅读（带已读进度）与版本对比（UC01 / UC02 / UC14）。
 */
import { api } from '../api.js';
import { store } from '../store.js';
import { apiUrl, closeModal, confirmModal, esc, fmtDate, openModal, renderEmpty, toast, toneOf } from '../ui.js';

export async function renderGuides(ctx) {
  const canEdit = (store.user.roles || []).some((r) => r === 'ADMIN' || r === 'TEACHER');
  ctx.setHeader(
    '标注指南管理',
    '所有标注与校验规则严格跟随指南版本；已被任务引用的版本不可修改标签',
    canEdit ? `
      <a class="btn btn-secondary btn-sm" href="${apiUrl('/api/guides/template?fmt=xlsx')}">Excel 模板</a>
      <a class="btn btn-secondary btn-sm" href="${apiUrl('/api/guides/template?fmt=json')}">JSON 模板</a>
      <button class="btn btn-secondary btn-sm" id="gd-cmp">版本对比</button>
      <button class="btn btn-primary btn-sm" id="gd-import">导入新版本</button>
    ` : '<button class="btn btn-secondary btn-sm" id="gd-cmp">版本对比</button>'
  );

  const res = await api.get('/api/guides');
  const items = res.items || [];
  let selectedId = items[0]?.version_id || null;
  let filterCat = 'ALL'; // ALL | PROP | NON_ARG | UNREAD
  let filterKw = '';

  const paintDetail = async () => {
    const det = ctx.body.querySelector('#gd-detail');
    if (!selectedId) { det.innerHTML = renderEmpty('暂无指南版本'); return; }
    det.innerHTML = '<div class="muted small">正在加载指南内容…</div>';
    const g = await api.get(`/api/guides/${selectedId}`);
    const readSet = new Set(g.read_label_ids || []);
    const pct = g.labels.length ? Math.round((readSet.size / g.labels.length) * 100) : 0;

    const renderLabels = () => {
      const kw = filterKw.trim().toLowerCase();
      const shown = g.labels.filter((l) => {
        if (filterCat === 'PROP' && l.category !== 'PROP') return false;
        if (filterCat === 'NON_ARG' && l.category !== 'NON_ARG') return false;
        if (filterCat === 'UNREAD' && readSet.has(l.label_id)) return false;
        if (kw && !l.code.toLowerCase().includes(kw) && !l.name.toLowerCase().includes(kw) && !(l.definition || '').toLowerCase().includes(kw)) return false;
        return true;
      });
      const box = det.querySelector('#gd-lbox');
      if (!box) return;
      box.innerHTML = shown.length ? shown.map((l) => {
        const isRead = readSet.has(l.label_id);
        return `
          <div class="pop" style="${isRead ? 'border-color:var(--border);' : ''}">
            <div class="h">
              <span class="tag ${toneOf(l.root_code || l.code)}">${esc(l.code)}</span>
              <b>${esc(l.name)}</b>
              <span class="small muted">${l.category === 'NON_ARG' ? '非论证' : `L${l.level}`}${l.parent_code ? ` · 属 ${esc(l.parent_code)}` : ''}</span>
              <div class="right">
                <button class="btn btn-sm ${isRead ? 'btn-secondary' : 'btn-ghost'} mark-read" data-lid="${l.label_id}">${isRead ? '✓ 已学' : '标记已学'}</button>
              </div>
            </div>
            ${l.definition ? `<div class="def"><b>定义：</b>${esc(l.definition)}</div>` : ''}
            ${l.markers ? `<div class="mk"><b>标志词：</b>${esc(l.markers)}</div>` : ''}
            ${l.pos_examples ? `<div class="eg"><b>正例：</b>${esc(l.pos_examples)}</div>` : ''}
            ${l.neg_examples ? `<div class="eg" style="border-left-color:var(--danger);"><b>反例：</b>${esc(l.neg_examples)}</div>` : ''}
            ${l.hint ? `<div class="cf"><b>提示：</b>${esc(l.hint)}</div>` : ''}
          </div>
        `;
      }).join('') : renderEmpty('没有符合筛选条件的标签');
      box.querySelectorAll('.mark-read').forEach((b) => {
        b.onclick = async () => {
          await api.post(`/api/guides/${selectedId}/labels/${b.dataset.lid}/read`, {});
          paintDetail();
        };
      });
    };

    det.innerHTML = `
      <div class="between" style="align-items:flex-start;gap:16px;">
        <div class="grow">
          <h2 style="font-size:17px;">指南 ${esc(g.version_no)} <span class="tag ${g.status === 'CURRENT' ? 'success' : g.status === 'PUBLISHED' ? 'info' : 'plain'}">${g.status === 'CURRENT' ? '当前生效' : esc(g.status)}</span></h2>
          <div class="small muted2" style="margin-top:4px;">${esc(g.change_note || '无版本说明')} · 引用次数：${g.ref_cnt}</div>
        </div>
        <div style="flex:0 0 220px;">
          <div class="between small muted2"><span class="nowrap">我的学习进度</span><b class="nowrap">${readSet.size}/${g.labels.length}（${pct}%）</b></div>
          <div class="bar" style="margin-top:6px;"><i class="success" style="width:${pct}%"></i></div>
        </div>
      </div>
      <div class="divider"></div>
      <div class="between" style="flex-wrap:wrap;gap:8px;">
        <div class="seg" id="gd-cat">
          <button class="${filterCat === 'ALL' ? 'on' : ''}" data-c="ALL">全部 (${g.labels.length})</button>
          <button class="${filterCat === 'PROP' ? 'on' : ''}" data-c="PROP">命题</button>
          <button class="${filterCat === 'NON_ARG' ? 'on' : ''}" data-c="NON_ARG">非论证</button>
          <button class="${filterCat === 'UNREAD' ? 'on' : ''}" data-c="UNREAD">未学</button>
        </div>
        <input class="inp" id="gd-kw" placeholder="搜索标签代码、名称、定义…" value="${esc(filterKw)}" style="max-width:240px;" />
      </div>
      <div class="col" id="gd-lbox" style="gap:8px;"></div>
      <h3 style="font-size:14px;margin-top:8px;">关系类型（${g.relations.length}）</h3>
      <div class="tbl-wrap">
        <table class="data">
          <thead><tr><th>代码</th><th>名称</th><th>前提数</th><th>规则</th><th>图元</th><th>定义</th></tr></thead>
          <tbody>
            ${g.relations.map((r) => `<tr>
              <td><span class="tag info">${esc(r.code)}</span></td>
              <td class="nowrap"><b>${esc(r.name)}</b></td>
              <td class="nowrap">${r.min_premises}～${r.max_premises || '∞'}</td>
              <td class="small">${r.is_directed ? '有向' : '无向'}${r.require_mixed_level ? ' · 兼含个别与一般' : ''}${r.can_target_rel ? ' · 可指关系' : ''}</td>
              <td class="mono">${esc(r.glyph_type)}</td>
              <td class="small muted2">${esc(r.definition)}</td>
            </tr>`).join('')}
          </tbody>
        </table>
      </div>
    `;
    det.querySelectorAll('#gd-cat button').forEach((b) => {
      b.onclick = () => {
        filterCat = b.dataset.c;
        det.querySelectorAll('#gd-cat button').forEach((x) => x.classList.toggle('on', x === b));
        renderLabels();
      };
    });
    det.querySelector('#gd-kw').oninput = (e) => { filterKw = e.target.value; renderLabels(); };
    renderLabels();
  };

  ctx.body.innerHTML = `
    <div class="row" style="align-items:flex-start;">
      <div class="card" style="flex:0 0 340px;">
        <div class="card-head"><h2>版本列表（${items.length}）</h2></div>
        <div class="col" style="gap:8px;">
          ${items.map((g) => `
            <div class="cand ${g.version_id === selectedId ? 'picked' : ''} gd-pick" data-id="${g.version_id}" style="flex-direction:column;gap:6px;cursor:pointer;">
              <div class="between" style="width:100%;">
                <b>${esc(g.version_no)}</b>
                <span class="tag ${g.status === 'CURRENT' ? 'success' : g.status === 'PUBLISHED' ? 'info' : 'plain'}">${g.status === 'CURRENT' ? '当前生效' : g.status}</span>
              </div>
              <div class="small muted2">${esc(g.change_note || '—')}</div>
              <div class="small muted">命题类 ${g.prop_label_cnt} · 非论证 ${g.na_label_cnt} · 关系 ${g.rel_type_cnt} · ${fmtDate(g.issued_at || g.created_at)}</div>
              ${canEdit ? `
                <div class="wrap" style="margin-top:2px;">
                  ${g.status !== 'CURRENT' && g.status !== 'DISABLED' ? `<button class="btn btn-primary btn-sm gd-act" data-id="${g.version_id}" data-act="set_current">设为当前</button>` : ''}
                  ${g.status === 'DRAFT' ? `<button class="btn btn-secondary btn-sm gd-act" data-id="${g.version_id}" data-act="publish">发布</button>` : ''}
                  ${g.status === 'PUBLISHED' ? `<button class="btn btn-secondary btn-sm gd-act" data-id="${g.version_id}" data-act="disable">停用</button>` : ''}
                  ${g.status === 'DISABLED' ? `<button class="btn btn-secondary btn-sm gd-act" data-id="${g.version_id}" data-act="enable">启用</button>` : ''}
                  ${g.status === 'DRAFT' && g.ref_cnt === 0 ? `<button class="btn btn-danger btn-sm gd-del" data-id="${g.version_id}">删除</button>` : ''}
                </div>
              ` : ''}
            </div>
          `).join('')}
        </div>
      </div>
      <div class="card grow" id="gd-detail"></div>
    </div>
  `;

  ctx.body.querySelectorAll('.gd-pick').forEach((el) => {
    el.onclick = () => {
      selectedId = Number(el.dataset.id);
      ctx.body.querySelectorAll('.gd-pick').forEach((x) => x.classList.toggle('picked', x === el));
      paintDetail();
    };
  });
  ctx.body.querySelectorAll('.gd-act').forEach((b) => {
    b.onclick = async (e) => {
      e.stopPropagation();
      try {
        await api.post(`/api/guides/${b.dataset.id}/${b.dataset.act}`, {});
        toast('状态已更新', 'success');
        ctx.reload();
      } catch (err) { toast(err.message, 'danger'); }
    };
  });
  ctx.body.querySelectorAll('.gd-del').forEach((b) => {
    b.onclick = async (e) => {
      e.stopPropagation();
      if (!(await confirmModal({ title: '删除草稿指南', message: '确认删除该草稿版本吗？', danger: true }))) return;
      try { await api.delete(`/api/guides/${b.dataset.id}`); toast('已删除', 'info'); ctx.reload(); } catch (err) { toast(err.message, 'danger'); }
    };
  });

  document.getElementById('gd-cmp').onclick = () => {
    if (items.length < 2) return toast('至少需要 2 个版本才能对比', 'warning');
    const opts = items.map((g) => `<option value="${g.version_id}">${esc(g.version_no)} (${g.status})</option>`).join('');
    openModal({
      title: '指南版本差异对比',
      size: 'lg',
      bodyHtml: `
        <div class="row" style="align-items:flex-end;">
          <div class="field grow"><label>旧版本</label><select class="inp" id="gc-a">${opts}</select></div>
          <div class="field grow"><label>新版本</label><select class="inp" id="gc-b">${opts}</select></div>
          <button class="btn btn-primary" id="gc-go">对比</button>
          <a class="btn btn-secondary" id="gc-exp" href="#">导出 Excel</a>
        </div>
        <div id="gc-out"></div>
      `,
      onMount: (m) => {
        m.querySelector('#gc-a').value = items[1].version_id;
        m.querySelector('#gc-b').value = items[0].version_id;
        const run = async () => {
          const a = m.querySelector('#gc-a').value;
          const b = m.querySelector('#gc-b').value;
          m.querySelector('#gc-exp').href = apiUrl(`/api/guides/compare/export?from=${a}&to=${b}`);
          const r = await api.get(`/api/guides/compare?from=${a}&to=${b}`);
          const d = r.diff;
          m.querySelector('#gc-out').innerHTML = `
            <div class="grid-4" style="gap:8px;">
              <div class="stat success"><span class="k">新增</span><span class="v">${d.added.length}</span></div>
              <div class="stat danger"><span class="k">删除</span><span class="v">${d.removed.length}</span></div>
              <div class="stat warning"><span class="k">移动层级</span><span class="v">${d.moved.length}</span></div>
              <div class="stat primary"><span class="k">内容修改</span><span class="v">${d.modified.length}</span></div>
            </div>
            <div class="col" style="gap:6px;margin-top:8px;">
              ${d.added.map((x) => `<div class="notice success small"><b>[新增]</b> ${esc(x.code)} ${esc(x.name)}</div>`).join('')}
              ${d.removed.map((x) => `<div class="notice danger small"><b>[删除]</b> ${esc(x.code)} ${esc(x.name)}</div>`).join('')}
              ${d.moved.map((x) => `<div class="notice warning small"><b>[移位]</b> ${esc(x.code)} ${esc(x.name)}：${esc(x.from)} → ${esc(x.to)}</div>`).join('')}
              ${d.modified.map((x) => `<div class="notice info small"><b>[修改]</b> ${esc(x.code)} ${esc(x.name)}（${esc(x.fields.join('、'))}）</div>`).join('')}
            </div>
          `;
        };
        m.querySelector('#gc-go').onclick = run;
        run();
      },
    });
  };

  const impBtn = document.getElementById('gd-import');
  if (impBtn) {
    impBtn.onclick = () => {
      let preview = null;
      openModal({
        title: '导入标注指南（JSON / XLSX / DOCX）',
        size: 'lg',
        bodyHtml: `
          <div class="field">
            <label>选择模板文件（可先从右上角下载示例模板）</label>
            <input type="file" id="gi-file" accept=".json,.xlsx,.docx" class="inp" />
          </div>
          <div id="gi-preview"></div>
        `,
        footHtml: `
          <button class="btn btn-secondary" id="gi-no">取消</button>
          <button class="btn btn-secondary" id="gi-save-draft" disabled>保存为草稿</button>
          <button class="btn btn-primary" id="gi-save-pub" disabled>发布并设为当前</button>
        `,
        onMount: (m) => {
          m.querySelector('#gi-no').onclick = closeModal;
          const prevEl = m.querySelector('#gi-preview');
          const bDraft = m.querySelector('#gi-save-draft');
          const bPub = m.querySelector('#gi-save-pub');
          m.querySelector('#gi-file').onchange = async (e) => {
            const f = e.target.files[0];
            if (!f) return;
            const fd = new FormData();
            fd.append('file', f);
            prevEl.innerHTML = '<div class="muted small">正在解析并校验…</div>';
            try {
              preview = await api.post('/api/guides/import/preview', fd);
              const p = preview.parsed;
              const issues = p.issues || [];
              prevEl.innerHTML = `
                <div class="field-row">
                  <div class="field"><label>版本号</label><input class="inp" id="gi-ver" value="${esc(p.version_no)}" /></div>
                  <div class="field"><label>变更说明</label><input class="inp" id="gi-note" value="${esc(p.change_note)}" /></div>
                </div>
                <div class="small muted2" style="margin-top:8px;">解析到 <b>${p.labels.length}</b> 个标签、<b>${p.relations.length}</b> 类关系；校验问题 <b>${issues.length}</b> 条。${preview.base_version ? `对比 ${esc(preview.base_version)}：新增 ${preview.diff.added.length} / 删除 ${preview.diff.removed.length} / 移位 ${preview.diff.moved.length}。` : ''}</div>
                ${issues.length ? `<div class="notice danger small" style="flex-direction:column;align-items:flex-start;">${issues.map((x) => `<div>· ${esc(x.loc)}：${esc(x.message)}</div>`).join('')}</div>` : ''}
                ${preview.existing_version ? `<label class="small center warning" style="margin-top:6px;"><input type="checkbox" id="gi-ow" ${preview.existing_version.referenced ? 'disabled' : ''} /> 版本已存在，${preview.existing_version.referenced ? '已被引用不可覆盖' : '勾选以覆盖'}</label>` : ''}
              `;
              bDraft.disabled = false;
              bPub.disabled = false;
            } catch (err) {
              prevEl.innerHTML = `<div class="notice danger small">${esc(err.message)}</div>`;
              preview = null;
            }
          };
          const doConfirm = async (publish, setCur) => {
            if (!preview) return;
            try {
              await api.post('/api/guides/import/confirm', {
                file_id: preview.file_id,
                version_no: m.querySelector('#gi-ver').value,
                change_note: m.querySelector('#gi-note').value,
                labels: preview.parsed.labels,
                relations: preview.parsed.relations,
                publish,
                set_current: setCur,
                overwrite: !!m.querySelector('#gi-ow')?.checked,
              });
              toast('指南导入成功', 'success');
              closeModal();
              ctx.reload();
            } catch (err) { toast(err.message, 'danger'); }
          };
          bDraft.onclick = () => doConfirm(false, false);
          bPub.onclick = () => doConfirm(true, true);
        },
      });
    };
  }

  paintDetail();
}
