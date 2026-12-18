/**
 * 班级学情统计、知识点下钻与针对性练习布置（Stats.* / Assign.*）。
 */
import { api } from '../api.js';
import { apiUrl, closeModal, esc, fmtDate, openModal, renderEmpty, toast } from '../ui.js';

export async function renderStats(ctx) {
  ctx.setHeader('班级学情与定向练习', '查看各知识点正确率（不足 5 处标注为数据不足，不参与排序）并一键推送针对性练习', '<button class="btn btn-primary btn-sm" id="st-assign">布置针对性练习</button>');
  const cRes = await api.get('/api/classes');
  const classes = cRes.items || [];
  if (!classes.length) {
    ctx.body.innerHTML = `<div class="card">${renderEmpty('暂无可查看的教学班', '请先在系统管理中创建教学班并添加学生')}</div>`;
    return;
  }
  let classId = classes[0].class_id;
  let includeFormal = false;
  let dateFrom = '';
  let dateTo = '';

  const load = async () => {
    const qs = `includeFormal=${includeFormal}&from=${encodeURIComponent(dateFrom)}&to=${encodeURIComponent(dateTo)}`;
    const [st, exRes] = await Promise.all([
      api.get(`/api/stats/class/${classId}?${qs}`),
      api.get('/api/exercises'),
    ]);
    const lvMap = { MASTERED: 'success', FAIR: 'warning', WEAK: 'danger', INSUFFICIENT: 'plain' };
    const totAll = st.students.reduce((s, x) => s + x.total_cnt, 0);
    const okAll = st.students.reduce((s, x) => s + x.correct_cnt, 0);
    const avgRate = totAll ? ((okAll * 100) / totAll).toFixed(1) + '%' : '—';
    const weakCnt = st.kps.filter((k) => k.level === 'WEAK').length;

    ctx.body.innerHTML = `
      <div class="stat-row">
        <div class="stat"><span class="k">班级人数</span><span class="v">${st.students.length}</span><span class="s">已作答 ${st.students.filter((s) => s.total_cnt > 0).length} 人</span></div>
        <div class="stat primary"><span class="k">整体正确率</span><span class="v">${avgRate}</span><span class="s">累计评判 ${totAll} 处</span></div>
        <div class="stat danger"><span class="k">薄弱知识点</span><span class="v">${weakCnt}</span><span class="s">正确率 &lt; 50%</span></div>
        <div class="stat success"><span class="k">已布置练习</span><span class="v">${(exRes.items || []).length}</span><span class="s">邀请码 ${esc(st.class.invite_code)}</span></div>
      </div>
      <div class="card">
        <div class="between" style="flex-wrap:wrap;gap:10px;">
          <div class="center" style="flex-wrap:wrap;">
            <select class="inp" id="st-cls" style="width:200px;">
              ${classes.map((c) => `<option value="${c.class_id}" ${c.class_id === classId ? 'selected' : ''}>${esc(c.name)}（${c.member_cnt}人）</option>`).join('')}
            </select>
            <input type="date" class="inp" id="st-from" value="${esc(dateFrom)}" style="width:140px;" title="起始日期" />
            <span class="muted small">至</span>
            <input type="date" class="inp" id="st-to" value="${esc(dateTo)}" style="width:140px;" title="结束日期" />
            <label class="small center" style="cursor:pointer;"><input type="checkbox" id="st-formal" ${includeFormal ? 'checked' : ''} /> 合并正式标注自查</label>
          </div>
          <a class="btn btn-secondary btn-sm" href="${apiUrl(`/api/stats/class/${classId}/export?${qs}`)}">导出学情 Excel</a>
        </div>
        <div class="tbl-wrap" style="max-height:360px;">
          <table class="data">
            <thead><tr><th>知识点（点击下钻）</th><th>模块</th><th>正确 / 总处数</th><th>正确率</th><th>状态</th></tr></thead>
            <tbody>
              ${st.kps.length ? st.kps.map((k) => `
                <tr class="clickable kp-drill" data-kpid="${k.kp_id}">
                  <td><b>${esc(k.name)}</b> <span class="mono muted">${esc(k.kp_code)}</span></td>
                  <td><span class="tag plain">${esc(k.module)}</span></td>
                  <td class="small">${k.correct_cnt} / ${k.total_cnt}</td>
                  <td style="min-width:160px;">${k.rate !== null ? `<div class="between small"><b>${k.rate}%</b></div><div class="bar"><i class="${lvMap[k.level]}" style="width:${k.rate}%"></i></div>` : '<span class="muted small">数据不足 (&lt;5)</span>'}</td>
                  <td><span class="tag ${lvMap[k.level]}">${k.level === 'INSUFFICIENT' ? '数据不足' : k.level === 'WEAK' ? '薄弱' : k.level === 'FAIR' ? '一般' : '掌握'}</span></td>
                </tr>
              `).join('') : `<tr><td colspan="5">${renderEmpty('暂无统计数据')}</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h2>学生整体正确率</h2></div>
          <div class="tbl-wrap">
            <table class="data">
              <thead><tr><th>学号</th><th>姓名</th><th>正确 / 总数</th><th>正确率</th></tr></thead>
              <tbody>
                ${st.students.map((s) => `<tr>
                  <td class="mono">${esc(s.user_no)}</td>
                  <td><b>${esc(s.name)}</b></td>
                  <td class="small">${s.correct_cnt} / ${s.total_cnt}</td>
                  <td><b>${s.rate !== null ? `${s.rate}%` : '—'}</b></td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h2>已布置练习（${(exRes.items || []).length}）</h2></div>
          <div class="tbl-wrap">
            <table class="data">
              <thead><tr><th>练习</th><th>完成</th><th>截止</th><th>操作</th></tr></thead>
              <tbody>
                ${(exRes.items || []).map((e) => `<tr>
                  <td><b>${esc(e.title)}</b><div class="small muted">${esc(e.kp_name)} · ${esc(e.scope)}</div></td>
                  <td class="small">${e.done_cnt}/${e.target_cnt}</td>
                  <td class="small muted">${fmtDate(e.due_at)}</td>
                  <td><button class="btn btn-secondary btn-sm ex-res" data-id="${e.exercise_id}" data-title="${esc(e.title)}">明细</button></td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    ctx.body.querySelector('#st-cls').onchange = (e) => { classId = Number(e.target.value); load(); };
    ctx.body.querySelector('#st-formal').onchange = (e) => { includeFormal = e.target.checked; load(); };
    ctx.body.querySelector('#st-from').onchange = (e) => { dateFrom = e.target.value; load(); };
    ctx.body.querySelector('#st-to').onchange = (e) => { dateTo = e.target.value; load(); };
    ctx.body.querySelectorAll('.kp-drill').forEach((tr) => {
      tr.onclick = async () => {
        const det = await api.get(`/api/stats/class/${classId}/kp/${tr.dataset.kpid}?includeFormal=${includeFormal}`);
        openModal({
          title: `知识点下钻 · ${det.kp.name}`,
          size: 'lg',
          bodyHtml: `
            <div class="wrap">${det.error_types.map((e) => `<span class="tag danger">${esc(e.diff_type)} × ${e.cnt}</span>`).join('') || '<span class="muted small">暂无错题</span>'}</div>
            <h4 class="small">学生表现</h4>
            <table class="data"><thead><tr><th>学号</th><th>姓名</th><th>正确/总</th><th>正确率</th></tr></thead>
            <tbody>${det.students.map((s) => `<tr><td class="mono">${esc(s.user_no)}</td><td>${esc(s.name)}</td><td>${s.ok_cnt}/${s.total_cnt}</td><td>${s.rate ?? '—'}%</td></tr>`).join('')}</tbody></table>
            <h4 class="small" style="margin-top:8px;">近期典型错例</h4>
            <div class="col" style="gap:6px;">${det.quotes.map((q) => `<div class="notice warning small" style="flex-direction:column;align-items:flex-start;"><b>${esc(q.student_name)} · ${esc(q.diff_type)}（标准：${esc(q.std_text)} / 误标：${esc(q.my_text)}）</b><span>${esc(q.quote_snippet)}</span></div>`).join('')}</div>
          `,
          footHtml: `<button class="btn btn-primary" id="kd-close">关闭</button>`,
          onMount: (m) => { m.querySelector('#kd-close').onclick = closeModal; },
        });
      };
    });
    ctx.body.querySelectorAll('.ex-res').forEach((b) => {
      b.onclick = async () => {
        const r = await api.get(`/api/exercises/${b.dataset.id}/results`);
        openModal({
          title: `练习完成明细 · ${b.dataset.title}`,
          size: 'lg',
          bodyHtml: `
            <table class="data"><thead><tr><th>学号</th><th>姓名</th><th>提交次数</th><th>命题一致率</th><th>关系一致率</th><th>状态</th></tr></thead>
            <tbody>${(r.items || []).map((x) => `<tr><td class="mono">${esc(x.user_no)}</td><td>${esc(x.name)}</td><td>${x.submit_cnt}</td><td>${x.prop_rate ?? '—'}%</td><td>${x.rel_rate ?? '—'}%</td><td>${x.submit_cnt ? (x.is_late ? '<span class="tag warning">迟交</span>' : '<span class="tag success">按时</span>') : '<span class="tag plain">未交</span>'}</td></tr>`).join('')}</tbody></table>
          `,
          footHtml: `<button class="btn btn-primary" id="er-close">关闭</button>`,
          onMount: (m) => { m.querySelector('#er-close').onclick = closeModal; },
        });
      };
    });
  };

  document.getElementById('st-assign').onclick = async () => {
    const [kRes, sRes] = await Promise.all([api.get('/api/kps'), api.get('/api/samples')]);
    const pubSamples = (sRes.items || []).filter((s) => s.status === 'PUBLISHED');
    openModal({
      title: '布置针对性练习',
      bodyHtml: `
        <div class="field"><label>练习标题</label><input class="inp" id="ae-ti" placeholder="如：第 2 次专项训练" /></div>
        <div class="field-row">
          <div class="field"><label>目标知识点</label><select class="inp" id="ae-kp">${(kRes.items || []).map((k) => `<option value="${k.kp_id}">${esc(k.kp_code)} ${esc(k.name)}</option>`).join('')}</select></div>
          <div class="field"><label>练习范围</label><select class="inp" id="ae-sc"><option value="BOTH">BOTH 命题+关系</option><option value="PROP">PROP 仅命题</option><option value="REL">REL 仅关系</option></select></div>
        </div>
        <div class="field">
          <label>选择已发布标准样例（多选将自动拆分为多条练习）</label>
          <div class="col" style="gap:4px;border:1px solid var(--border);padding:8px;border-radius:6px;max-height:110px;overflow-y:auto;">
            ${pubSamples.map((s) => `<label class="small center"><input type="checkbox" class="ae-std" value="${s.std_id}" /> ${esc(s.case_no)} · ${esc(s.title)}</label>`).join('') || '<span class="small muted">暂无已发布标准样例</span>'}
          </div>
        </div>
        <div class="field-row">
          <div class="field"><label>推送对象</label><select class="inp" id="ae-tm"><option value="ALL">全班学生</option><option value="THRESHOLD">仅低于阈值的薄弱学生</option></select></div>
          <div class="field"><label>掌握率阈值（%）</label><input class="inp" type="number" id="ae-thr" value="60" min="0" max="100" /></div>
        </div>
        <div class="field"><label>截止日期</label><input class="inp" type="date" id="ae-due" /></div>
        <div class="field"><label>练习要求</label><input class="inp" id="ae-ins" placeholder="可选" /></div>
      `,
      footHtml: `<button class="btn btn-secondary" id="ae-no">取消</button><button class="btn btn-primary" id="ae-ok">立即布置并通知</button>`,
      onMount: (m) => {
        m.querySelector('#ae-no').onclick = closeModal;
        m.querySelector('#ae-ok').onclick = async () => {
          const sids = [...m.querySelectorAll('.ae-std:checked')].map((x) => Number(x.value));
          try {
            const r = await api.post('/api/exercises', {
              class_id: classId,
              kp_id: Number(m.querySelector('#ae-kp').value),
              std_ids: sids,
              title: m.querySelector('#ae-ti').value,
              scope: m.querySelector('#ae-sc').value,
              target_mode: m.querySelector('#ae-tm').value,
              threshold: Number(m.querySelector('#ae-thr').value),
              due_at: m.querySelector('#ae-due').value || null,
              instruction: m.querySelector('#ae-ins').value,
              publish: true,
            });
            toast(`已成功发布 ${r.items.length} 条练习`, 'success');
            closeModal();
            load();
          } catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };

  load();
}
