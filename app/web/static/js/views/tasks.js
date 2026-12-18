/**
 * 标注任务管理、均匀自动分配、进度看板与催办（UC04 / UC05）。
 */
import { api } from '../api.js';
import { store } from '../store.js';
import { apiUrl, closeModal, confirmModal, esc, fmtDate, openModal, renderEmpty, stageTag, toast } from '../ui.js';

export async function renderTasks(ctx) {
  const canManage = (store.user.roles || []).some((r) => r === 'ADMIN' || r === 'TEACHER');
  ctx.setHeader(
    '标注任务管理',
    '按指南版本组织科研标注任务，支持均匀自动分配、进度追踪与一键催办',
    canManage ? '<button class="btn btn-primary btn-sm" id="tk-new">新建标注任务</button>' : ''
  );

  const res = await api.get('/api/tasks');
  const items = res.items || [];
  ctx.body.innerHTML = `
    <div class="card">
      ${items.length ? `
        <div class="tbl-wrap">
          <table class="data">
            <thead><tr><th>任务名称</th><th>绑定指南</th><th>状态</th><th>进度（定稿/总数）</th><th>待裁定</th><th>截止日期</th><th>操作</th></tr></thead>
            <tbody>
              ${items.map((t) => {
                const pct = t.total_cases ? Math.round((t.done_cases / t.total_cases) * 100) : 0;
                const st = { DRAFT: ['plain', '草稿'], ACTIVE: ['info', '进行中'], COMPLETED: ['success', '已完成'] }[t.status] || ['plain', t.status];
                return `<tr>
                  <td><b>${esc(t.name)}</b><div class="small muted">${esc(t.description || '')}</div></td>
                  <td><span class="tag plain">${esc(t.version_no)}</span></td>
                  <td><span class="tag ${st[0]}">${st[1]}</span></td>
                  <td style="min-width:150px;">
                    <div class="between small"><span>${t.done_cases}/${t.total_cases}</span><span>${pct}%</span></div>
                    <div class="bar"><i class="${pct === 100 ? 'success' : ''}" style="width:${pct}%"></i></div>
                  </td>
                  <td>${t.judge_cases || 0}</td>
                  <td class="small muted">${fmtDate(t.due_at)}</td>
                  <td class="nowrap">
                    <a class="btn btn-secondary btn-sm" href="#task/${t.task_id}">详情与进度</a>
                    ${canManage && t.status === 'DRAFT' ? `<button class="btn btn-primary btn-sm tk-pub" data-id="${t.task_id}">发布</button>` : ''}
                    ${canManage && t.status === 'DRAFT' ? `<button class="btn btn-danger btn-sm tk-del" data-id="${t.task_id}">删除</button>` : ''}
                  </td>
                </tr>`;
              }).join('')}
            </tbody>
          </table>
        </div>
      ` : renderEmpty('暂无标注任务')}
    </div>
  `;

  ctx.body.querySelectorAll('.tk-pub').forEach((b) => {
    b.onclick = async () => {
      try { await api.post(`/api/tasks/${b.dataset.id}/publish`, {}); toast('任务已发布并通知标注员', 'success'); ctx.reload(); }
      catch (e) { toast(e.message, 'danger'); }
    };
  });
  ctx.body.querySelectorAll('.tk-del').forEach((b) => {
    b.onclick = async () => {
      if (!(await confirmModal({ title: '删除草稿任务', message: '确认删除该任务吗？', danger: true }))) return;
      try { await api.delete(`/api/tasks/${b.dataset.id}`); toast('已删除', 'info'); ctx.reload(); }
      catch (e) { toast(e.message, 'danger'); }
    };
  });

  const newBtn = document.getElementById('tk-new');
  if (newBtn) {
    newBtn.onclick = async () => {
      const [gRes, cRes, uRes] = await Promise.all([
        api.get('/api/guides'),
        api.get('/api/cases?status=UNASSIGNED&page_size=100'),
        api.get('/api/users?status=ACTIVE&page_size=200'),
      ]);
      const guides = (gRes.items || []).filter((g) => g.status === 'CURRENT' || g.status === 'PUBLISHED');
      const cases = cRes.items || [];
      const users = uRes.items || [];
      const anns = users.filter((u) => (u.roles || []).includes('ANNOTATOR') || (u.roles || []).includes('STUDENT'));
      const judges = users.filter((u) => (u.roles || []).includes('JUDGE') || (u.roles || []).includes('TEACHER') || (u.roles || []).includes('ADMIN'));
      let plan = [];

      openModal({
        title: '新建标注任务（支持均匀自动分配）',
        size: 'lg',
        bodyHtml: `
          <div class="field-row">
            <div class="field"><label>任务名称</label><input class="inp" id="tn-name" placeholder="如：技术秘密案例第三批" /></div>
            <div class="field"><label>绑定指南版本（发布后不可改）</label><select class="inp" id="tn-gd">${guides.map((g) => `<option value="${g.version_id}">${esc(g.version_no)} (${g.status})</option>`).join('')}</select></div>
          </div>
          <div class="field-row">
            <div class="field"><label>截止日期</label><input class="inp" type="date" id="tn-due" /></div>
            <div class="field"><label>每份文书标注人数（1～5）</label><input class="inp" type="number" id="tn-per" value="2" min="1" max="5" /></div>
          </div>
          <div class="field"><label>任务说明</label><input class="inp" id="tn-desc" placeholder="可选" /></div>
          <div class="field">
            <label>选择待分配文书（${cases.length} 份可用）</label>
            <div class="wrap" style="max-height:110px;overflow-y:auto;border:1px solid var(--border);padding:8px;border-radius:6px;">
              ${cases.length ? cases.map((c) => `<label class="small center" style="margin-right:10px;"><input type="checkbox" class="tn-case" value="${c.case_id}" checked /> ${esc(c.case_no)}</label>`).join('') : '<span class="small muted">暂无待分配文书，请先在文书库导入并确认</span>'}
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>候选标注员</label>
              <div class="wrap" style="max-height:100px;overflow-y:auto;border:1px solid var(--border);padding:8px;border-radius:6px;">
                ${anns.map((u) => `<label class="small center" style="margin-right:8px;"><input type="checkbox" class="tn-ann" value="${u.user_id}" checked /> ${esc(u.name)}</label>`).join('')}
              </div>
            </div>
            <div class="field">
              <label>候选裁定者</label>
              <div class="wrap" style="max-height:100px;overflow-y:auto;border:1px solid var(--border);padding:8px;border-radius:6px;">
                ${judges.map((u) => `<label class="small center" style="margin-right:8px;"><input type="checkbox" class="tn-jdg" value="${u.user_id}" checked /> ${esc(u.name)}</label>`).join('')}
              </div>
            </div>
          </div>
          <button class="btn btn-secondary btn-sm" id="tn-auto" style="align-self:flex-start;">生成均匀分配方案（极差 ≤ 1）</button>
          <div id="tn-plan"></div>
        `,
        footHtml: `
          <button class="btn btn-secondary" id="tn-no">取消</button>
          <button class="btn btn-secondary" id="tn-draft">存为草稿</button>
          <button class="btn btn-primary" id="tn-pub">创建并发布</button>
        `,
        onMount: (m) => {
          m.querySelector('#tn-no').onclick = closeModal;
          const uName = (id) => users.find((u) => u.user_id === id)?.name || `#${id}`;
          const cNo = (id) => cases.find((c) => c.case_id === id)?.case_no || `#${id}`;
          m.querySelector('#tn-auto').onclick = async () => {
            const cids = [...m.querySelectorAll('.tn-case:checked')].map((x) => Number(x.value));
            const aids = [...m.querySelectorAll('.tn-ann:checked')].map((x) => Number(x.value));
            const jids = [...m.querySelectorAll('.tn-jdg:checked')].map((x) => Number(x.value));
            try {
              const r = await api.post('/api/tasks/auto-assign', { case_ids: cids, annotator_ids: aids, judge_ids: jids, per_case: Number(m.querySelector('#tn-per').value) });
              plan = r.assignments;
              m.querySelector('#tn-plan').innerHTML = `
                <table class="data"><thead><tr><th>文书</th><th>标注员</th><th>裁定者</th></tr></thead>
                <tbody>${plan.map((p) => `<tr><td>${esc(cNo(p.case_id))}</td><td>${p.annotator_ids.map(uName).map(esc).join('、')}</td><td>${esc(uName(p.judge_id))}${p.same_role_warning ? ' <span class="tag warning">同人兼任</span>' : ''}</td></tr>`).join('')}</tbody></table>
              `;
            } catch (e) { toast(e.message, 'danger'); }
          };
          const submit = async (publish) => {
            try {
              await api.post('/api/tasks', {
                name: m.querySelector('#tn-name').value,
                guide_version_id: Number(m.querySelector('#tn-gd').value),
                due_at: m.querySelector('#tn-due').value || null,
                description: m.querySelector('#tn-desc').value,
                assignments: plan,
                publish,
              });
              toast(publish ? '任务已创建并发布' : '草稿任务已创建', 'success');
              closeModal();
              ctx.reload();
            } catch (e) { toast(e.message, 'danger'); }
          };
          m.querySelector('#tn-draft').onclick = () => submit(false);
          m.querySelector('#tn-pub').onclick = () => submit(true);
        },
      });
    };
  }
}

export async function renderTaskDetail(ctx, taskId) {
  const canManage = (store.user.roles || []).some((r) => r === 'ADMIN' || r === 'TEACHER' || r === 'JUDGE');
  ctx.setHeader('任务详情与进度', '正在加载…');
  const prog = canManage ? await api.get(`/api/tasks/${taskId}/progress`) : { task: await api.get(`/api/tasks/${taskId}`), stage_counts: {}, by_person: [] };
  const t = prog.task;

  ctx.setHeader(
    t.name,
    `指南 ${t.version_no} · 状态：${t.status} · 截止：${fmtDate(t.due_at)}`,
    `
      ${canManage ? `<a class="btn btn-secondary btn-sm" href="${apiUrl(`/api/tasks/${taskId}/assign-export`)}">导出分配表</a>` : ''}
      ${canManage && t.status === 'DRAFT' ? `<button class="btn btn-primary btn-sm" id="td-pub">发布任务</button>` : ''}
      <a class="btn btn-secondary btn-sm" href="#tasks">返回</a>
    `
  );

  const sc = prog.stage_counts || {};
  ctx.body.innerHTML = `
    ${canManage ? `
      <div class="stat-row">
        <div class="stat"><span class="k">命题标注中</span><span class="v">${sc.PROP_ANNOTATING || 0}</span></div>
        <div class="stat warning"><span class="k">待命题裁定</span><span class="v">${sc.WAIT_PROP_JUDGE || 0}</span></div>
        <div class="stat primary"><span class="k">关系标注中</span><span class="v">${sc.REL_ANNOTATING || 0}</span></div>
        <div class="stat warning"><span class="k">待关系裁定</span><span class="v">${sc.WAIT_REL_JUDGE || 0}</span></div>
        <div class="stat success"><span class="k">已完成</span><span class="v">${sc.COMPLETED || 0}</span></div>
      </div>
    ` : ''}
    <div class="card">
      <div class="card-head"><h2>文书列表与流转状态（${t.cases.length}）</h2></div>
      <div class="tbl-wrap">
        <table class="data">
          <thead><tr><th>案号 / 标题</th><th>阶段</th><th>标注员与提交态</th><th>裁定者</th><th>快捷入口</th></tr></thead>
          <tbody>
            ${t.cases.map((tc) => `<tr>
              <td><b>${esc(tc.case_no)}</b><div class="small muted">${esc(tc.title)}</div></td>
              <td>${stageTag(tc.stage)} ${tc.open_expert_cnt ? `<span class="tag danger">专家 ${tc.open_expert_cnt}</span>` : ''} ${tc.overdue ? '<span class="tag danger">已逾期</span>' : ''}</td>
              <td>
                <div class="wrap">
                  ${tc.assignees.map((a) => {
                    const done = tc.stage === 'PROP_ANNOTATING' ? a.prop_status === 'SUBMITTED' : (tc.stage === 'REL_ANNOTATING' ? a.rel_status === 'SUBMITTED' : true);
                    return `<span class="tag ${done ? 'success' : 'plain'}">${esc(a.name)}${canManage && !done ? ` <button class="remind-btn" data-tc="${tc.tc_id}" data-uid="${a.user_id}" title="催办" style="color:var(--warning);font-weight:700;">催</button>` : ''}</span>`;
                  }).join('')}
                </div>
              </td>
              <td class="small">${esc(tc.judge_name || '—')}${tc.same_role_warning ? ' <span class="tag warning">同人</span>' : ''}</td>
              <td class="nowrap">
                ${(() => {
                  const isMine = tc.assignees.some((a) => a.user_id === store.user.user_id);
                  const isAdminOrTeacher = (store.user.roles || []).some((r) => r === 'ADMIN' || r === 'TEACHER');
                  const btns = [];
                  if (tc.stage === 'PROP_ANNOTATING' && isMine) btns.push(`<a class="btn btn-primary btn-sm" href="#annotate-prop/${tc.tc_id}">标命题</a>`);
                  if (tc.stage === 'REL_ANNOTATING' && isMine) btns.push(`<a class="btn btn-primary btn-sm" href="#annotate-rel/${tc.tc_id}">标关系</a>`);
                  if (isAdminOrTeacher && (tc.stage === 'PROP_ANNOTATING' || tc.stage === 'REL_ANNOTATING')) {
                    btns.push(`<button class="btn btn-secondary btn-sm tc-reassign" data-tc="${tc.tc_id}" data-cno="${esc(tc.case_no)}" data-stage="${tc.stage}">改派</button>`);
                  }
                  if (tc.stage === 'WAIT_PROP_JUDGE' && canManage) btns.push(`<a class="btn btn-primary btn-sm" href="#adjudicate-prop/${tc.tc_id}">命题裁定</a>`);
                  if (tc.stage === 'WAIT_REL_JUDGE' && canManage) btns.push(`<a class="btn btn-primary btn-sm" href="#adjudicate-rel/${tc.tc_id}">关系裁定</a>`);
                  if (tc.stage === 'COMPLETED' && canManage) {
                    btns.push(`<a class="btn btn-secondary btn-sm" href="#adjudicate-rel/${tc.tc_id}">看定稿</a>`);
                    if (isAdminOrTeacher) btns.push(`<button class="btn btn-ghost btn-sm tc-copy-std" data-tc="${tc.tc_id}">复制为样例</button>`);
                  }
                  return btns.join(' ') || '<span class="muted small">—</span>';
                })()}
              </td>
            </tr>`).join('')}
          </tbody>
        </table>
      </div>
    </div>
    ${canManage && prog.by_person?.length ? `
      <div class="card">
        <div class="card-head"><h2>按人员进度统计</h2></div>
        <div class="tbl-wrap">
          <table class="data">
            <thead><tr><th>学工号</th><th>姓名</th><th>分配数</th><th>命题已交</th><th>关系已交</th></tr></thead>
            <tbody>
              ${prog.by_person.map((p) => `<tr><td class="mono">${esc(p.user_no)}</td><td><b>${esc(p.name)}</b></td><td>${p.total}</td><td>${p.prop_done}/${p.total}</td><td>${p.rel_done}/${p.total}</td></tr>`).join('')}
            </tbody>
          </table>
        </div>
      </div>
    ` : ''}
  `;

  const pubBtn = document.getElementById('td-pub');
  if (pubBtn) pubBtn.onclick = async () => {
    try { await api.post(`/api/tasks/${taskId}/publish`, {}); toast('任务已发布', 'success'); ctx.reload(); }
    catch (e) { toast(e.message, 'danger'); }
  };
  ctx.body.querySelectorAll('.remind-btn').forEach((b) => {
    b.onclick = async (e) => {
      e.stopPropagation();
      try {
        const r = await api.post(`/api/tc/${b.dataset.tc}/remind`, { user_id: Number(b.dataset.uid) });
        toast(r.message, 'success');
      } catch (err) { toast(err.message, 'warning'); }
    };
  });
  ctx.body.querySelectorAll('.tc-reassign').forEach((b) => {
    b.onclick = async () => {
      const tc = t.cases.find((x) => x.tc_id === Number(b.dataset.tc));
      const uRes = await api.get('/api/users?status=ACTIVE&page_size=200');
      const anns = (uRes.items || []).filter((u) => (u.roles || []).includes('ANNOTATOR') || (u.roles || []).includes('STUDENT'));
      const unsub = tc.assignees.filter((a) => (b.dataset.stage === 'PROP_ANNOTATING' ? a.prop_status !== 'SUBMITTED' : a.rel_status !== 'SUBMITTED'));
      if (!unsub.length) return toast('当前阶段所有标注员均已提交，无法改派', 'warning');
      openModal({
        title: `改派标注员 · ${b.dataset.cno}`,
        bodyHtml: `
          <div class="field"><label>原标注员（仅未提交者可改派，原草稿将被清空）</label>
            <select class="inp" id="ra-old">${unsub.map((a) => `<option value="${a.user_id}">${esc(a.name)} (${esc(a.user_no)})</option>`).join('')}</select>
          </div>
          <div class="field"><label>新标注员</label>
            <select class="inp" id="ra-new">${anns.map((u) => `<option value="${u.user_id}">${esc(u.name)} (${esc(u.user_no)})</option>`).join('')}</select>
          </div>
        `,
        footHtml: '<button class="btn btn-secondary" id="ra-no">取消</button><button class="btn btn-primary" id="ra-ok">确认改派</button>',
        onMount: (m) => {
          m.querySelector('#ra-no').onclick = closeModal;
          m.querySelector('#ra-ok').onclick = async () => {
            try {
              await api.post(`/api/tc/${b.dataset.tc}/reassign`, { old_user_id: Number(m.querySelector('#ra-old').value), new_user_id: Number(m.querySelector('#ra-new').value) });
              toast('改派成功', 'success'); closeModal(); ctx.reload();
            } catch (e) { toast(e.message, 'danger'); }
          };
        },
      });
    };
  });
  ctx.body.querySelectorAll('.tc-copy-std').forEach((b) => {
    b.onclick = async () => {
      try {
        const r = await api.post('/api/samples', { from_tc_id: Number(b.dataset.tc), difficulty: 'MEDIUM', note: '由正式定稿任务复制生成' });
        toast('已复制为标准样例', 'success');
        location.hash = `#sample/${r.sample.std_id}`;
      } catch (e) { toast(e.message, 'warning'); }
    };
  });
}
