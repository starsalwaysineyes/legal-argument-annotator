/**
 * 工作台首页（按角色定制卡片，避免空/无权卡片）。
 */
import { api } from '../api.js';
import { ROLE_LABELS, store } from '../store.js';
import { esc, fmtDate, fmtTime, renderEmpty, stageTag } from '../ui.js';

export async function renderDashboard(ctx) {
  const user = store.user;
  ctx.setHeader('工作台首页', `${user.name} · 当前身份：${ROLE_LABELS[user.active_role] || user.active_role}`);
  ctx.body.innerHTML = '<div class="muted">正在加载工作台数据…</div>';
  const d = await api.get('/api/dashboard');
  store.setUnread(d.counts.unread_notifs);
  const c = d.counts;
  const role = user.active_role;
  const canJudge = (user.roles || []).some((r) => ['ADMIN', 'TEACHER', 'JUDGE'].includes(r));

  let statsHtml = '';
  if (role === 'ADMIN' || role === 'TEACHER') {
    statsHtml = `
      <div class="stat primary"><span class="k">进行中任务</span><span class="v">${c.active_tasks}</span><span class="s">已定稿文书 ${c.completed_cases} 份</span></div>
      <div class="stat"><span class="k">文书库总量</span><span class="v">${c.cases}</span><span class="s">当前指南 ${esc(d.current_guide?.version_no || '未设')}</span></div>
      <div class="stat warning"><span class="k">待裁定文书</span><span class="v">${c.pending_judge}</span><span class="s">待专家裁决 ${c.open_experts} 条</span></div>
      <div class="stat success"><span class="k">启用用户数</span><span class="v">${c.users}</span><span class="s">未读通知 ${c.unread_notifs} 条</span></div>
    `;
  } else if (role === 'JUDGE') {
    statsHtml = `
      <div class="stat warning"><span class="k">待我裁定</span><span class="v">${c.pending_judge}</span><span class="s">命题与关系裁定队列</span></div>
      <div class="stat danger"><span class="k">待专家裁决</span><span class="v">${c.open_experts}</span><span class="s">结案前阻断定稿</span></div>
      <div class="stat success"><span class="k">已定稿文书</span><span class="v">${c.completed_cases}</span><span class="s">全平台累计</span></div>
      <div class="stat"><span class="k">当前指南版本</span><span class="v">${esc(d.current_guide?.version_no || '—')}</span><span class="s">未读通知 ${c.unread_notifs} 条</span></div>
    `;
  } else {
    statsHtml = `
      <div class="stat primary"><span class="k">待完成标注</span><span class="v">${c.my_todo_ann}</span><span class="s">正式科研标注任务</span></div>
      <div class="stat warning"><span class="k">待完成练习</span><span class="v">${c.my_todo_ex}</span><span class="s">教师布置的专项练习</span></div>
      <div class="stat danger"><span class="k">薄弱知识点</span><span class="v">${c.weak_kps}</span><span class="s">近 10 次正确率 &lt; 50%</span></div>
      <div class="stat"><span class="k">当前指南</span><span class="v">${esc(d.current_guide?.version_no || '—')}</span><span class="s">未读通知 ${c.unread_notifs} 条</span></div>
    `;
  }

  const cardAnn = (() => {
    const rows = d.my_annotations.map((x) => {
      let action = '';
      if (x.stage === 'PROP_ANNOTATING') {
        action = x.prop_status === 'SUBMITTED' ? '<span class="tag success">已交命题</span>' : `<a class="btn btn-primary btn-sm" href="#annotate-prop/${x.tc_id}">标命题</a>`;
      } else if (x.stage === 'REL_ANNOTATING') {
        action = x.rel_status === 'SUBMITTED' ? '<span class="tag success">已交关系</span>' : `<a class="btn btn-primary btn-sm" href="#annotate-rel/${x.tc_id}">标关系</a>`;
      } else if (x.stage === 'COMPLETED') {
        action = `<a class="btn btn-secondary btn-sm" href="#practice">自查对比</a>`;
      } else {
        action = `<a class="btn btn-secondary btn-sm" href="#annotate-prop/${x.tc_id}">只读查看</a>`;
      }
      return `<tr>
        <td><b>${esc(x.case_no)}</b><div class="small muted">${esc(x.title)}</div></td>
        <td>${stageTag(x.stage)}</td>
        <td class="small muted nowrap">${fmtDate(x.deadline)}</td>
        <td>${action}</td>
      </tr>`;
    }).join('');
    return `<div class="card"><div class="card-head"><h2>我的标注任务</h2><a class="small" href="#tasks">全部任务 →</a></div>${rows ? `<div class="tbl-wrap"><table class="data"><thead><tr><th>文书</th><th>阶段</th><th>截止</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>` : renderEmpty('暂无分配的标注任务')}</div>`;
  })();

  const cardWeak = (() => {
    const list = d.weak_kps || [];
    const rows = list.map((k) => {
      const cls = k.level === 'WEAK' ? 'danger' : 'warning';
      return `<tr>
        <td><b>${esc(k.name)}</b> <span class="mono muted">${esc(k.kp_code)}</span></td>
        <td class="small">${k.window_correct_cnt}/${k.window_cnt}</td>
        <td style="min-width:110px;"><div class="bar"><i class="${cls}" style="width:${k.master_rate ?? 0}%"></i></div></td>
        <td><span class="tag ${cls}">${k.master_rate}%</span></td>
      </tr>`;
    }).join('');
    return `<div class="card"><div class="card-head"><h2>待巩固薄弱知识点</h2><a class="small" href="#mastery">全部掌握度 →</a></div>${rows ? `<div class="tbl-wrap"><table class="data"><thead><tr><th>知识点</th><th>对/总</th><th>进度</th><th>掌握率</th></tr></thead><tbody>${rows}</tbody></table></div>` : renderEmpty('目前暂无薄弱知识点', '继续保持，或在练习中心挑战进阶样例')}</div>`;
  })();

  const cardJudge = (() => {
    const rows = d.my_judgements.map((x) => {
      const isProp = x.stage === 'WAIT_PROP_JUDGE';
      return `<tr>
        <td><b>${esc(x.case_no)}</b><div class="small muted">${esc(x.title)}</div></td>
        <td>${stageTag(x.stage)} ${x.open_expert_cnt ? `<span class="tag danger">待专家 ${x.open_expert_cnt}</span>` : ''}</td>
        <td class="small muted nowrap">${fmtDate(x.deadline)}</td>
        <td><a class="btn btn-primary btn-sm" href="#adjudicate-${isProp ? 'prop' : 'rel'}/${x.tc_id}">去裁定</a></td>
      </tr>`;
    }).join('');
    return `<div class="card"><div class="card-head"><h2>待裁定队列</h2><a class="small" href="#judge-queue">全部队列 →</a></div>${rows ? `<div class="tbl-wrap"><table class="data"><thead><tr><th>文书</th><th>阶段</th><th>截止</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>` : renderEmpty('当前无待裁定文书')}</div>`;
  })();

  const cardTasks = (() => {
    const rows = (d.task_overview || []).map((t) => {
      const pct = t.total_cases ? Math.round((t.done_cases / t.total_cases) * 100) : 0;
      return `<tr>
        <td><b>${esc(t.name)}</b><div class="small muted">指南 ${esc(t.version_no)} · 待裁定 ${t.judge_cases || 0}</div></td>
        <td style="min-width:130px;"><div class="between small"><span>${t.done_cases}/${t.total_cases}</span><span>${pct}%</span></div><div class="bar"><i class="${pct === 100 ? 'success' : ''}" style="width:${pct}%"></i></div></td>
        <td class="small muted nowrap">${fmtDate(t.due_at)}</td>
        <td><a class="btn btn-secondary btn-sm" href="#task/${t.task_id}">进度</a></td>
      </tr>`;
    }).join('');
    return `<div class="card"><div class="card-head"><h2>标注任务总览</h2><a class="small" href="#tasks">管理任务 →</a></div>${rows ? `<div class="tbl-wrap"><table class="data"><thead><tr><th>任务</th><th>定稿进度</th><th>截止</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>` : renderEmpty('暂无标注任务')}</div>`;
  })();

  const cardFeedback = (() => {
    const fbLabel = { GUIDE_FB: '指南建议', DIFF_Q: '差异提问', REL_MSG: '关系留言', REVIEW_MSG: '复核反馈' };
    const rows = (d.recent_feedback || []).map((f) => `
      <a class="notif-row ${f.status === 'OPEN' ? 'unread' : ''}" href="#notifications" style="color:inherit;">
        <span class="udot"></span>
        <div class="grow">
          <div class="between"><span class="center"><span class="tag plain">${esc(fbLabel[f.msg_type] || f.msg_type)}</span><b class="small">${esc(f.sender_name)}</b></span><span class="tag ${f.status === 'REPLIED' ? 'success' : 'warning'}">${f.status === 'REPLIED' ? '已回复' : '待回复'}</span></div>
          <div class="small muted2" style="margin-top:3px;">${esc(f.content)}</div>
        </div>
      </a>
    `).join('');
    return `<div class="card"><div class="card-head"><h2>最近反馈与提问</h2><a class="small" href="#notifications">去处理 →</a></div>${rows ? `<div class="col" style="gap:8px;">${rows}</div>` : renderEmpty('暂无师生反馈')}</div>`;
  })();

  const cardEx = (() => {
    const rows = d.my_exercises.map((x) => `<tr>
      <td><b>${esc(x.title)}</b><div class="small muted">${esc(x.kp_name)} · ${esc(x.case_no)}</div></td>
      <td><span class="tag plain">${esc(x.scope)}</span></td>
      <td>${x.done_cnt > 0 ? '<span class="tag success">已完成</span>' : '<span class="tag warning">待完成</span>'}</td>
      <td><a class="btn btn-secondary btn-sm" href="#practice">前往</a></td>
    </tr>`).join('');
    return `<div class="card"><div class="card-head"><h2>我的专项练习</h2><a class="small" href="#practice">进入练习中心 →</a></div>${rows ? `<div class="tbl-wrap"><table class="data"><thead><tr><th>练习</th><th>范围</th><th>状态</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>` : renderEmpty('暂无布置的练习', '可在练习中心自由挑选标准样例')}</div>`;
  })();

  const cardNotif = (() => {
    const rows = d.notifications.map((n) => `
      <a class="notif-row ${n.is_read ? '' : 'unread'}" href="${esc(n.link || '#notifications')}" style="color:inherit;">
        <span class="udot"></span>
        <div class="grow">
          <div class="between"><b class="small">${esc(n.title)}</b><span class="muted" style="font-size:11px;">${fmtTime(n.created_at)}</span></div>
          <div class="small muted2" style="margin-top:2px;">${esc(n.content)}</div>
        </div>
      </a>
    `).join('');
    return `<div class="card"><div class="card-head"><h2>最新站内通知</h2><a class="small" href="#notifications">全部通知 →</a></div>${rows ? `<div class="col" style="gap:8px;">${rows}</div>` : renderEmpty('暂无通知')}</div>`;
  })();

  const isStaff = (role === 'ADMIN' || role === 'TEACHER') || (role === 'JUDGE' && canJudge);
  const gridHtml = isStaff
    ? `<div class="grid-2">${cardTasks}${cardJudge}</div><div class="grid-2">${cardFeedback}${cardNotif}</div>`
    : `<div class="grid-2">${cardAnn}${cardWeak}</div><div class="grid-2">${cardEx}${cardNotif}</div>`;

  ctx.body.innerHTML = `
    <div class="stat-row">${statsHtml}</div>
    ${d.current_guide ? `
      <div class="notice info between">
        <div><b>当前生效指南：${esc(d.current_guide.version_no)}</b>　${esc(d.current_guide.change_note)}</div>
        <a class="btn btn-secondary btn-sm" href="#guides">查看指南详情</a>
      </div>
    ` : ''}
    ${gridHtml}
  `;
}
