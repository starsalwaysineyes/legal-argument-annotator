/**
 * 学生练习中心、两阶段练习工作台（青绿色主题 UI9）、评判对比报告与个人掌握度（UC17 / UC18）。
 */
import { api } from '../api.js';
import { closeModal, esc, fmtDate, fmtTime, openModal, renderEmpty, toast } from '../ui.js';
import { mountPropEditor } from './prop_editor.js';
import { mountRelEditor } from './rel_editor.js';

export async function renderPracticeHub(ctx) {
  ctx.setHeader('练习中心与正式自查', '练习数据与正式科研定稿严格隔离，提交后立即自动比对并更新掌握度', '<a class="btn btn-secondary btn-sm" href="#mastery">我的掌握度</a>');
  const d = await api.get('/api/practice/hub');

  ctx.body.innerHTML = `
    <div class="card">
      <div class="card-head"><h2>教师布置的专项练习（${d.exercises.length}）</h2></div>
      ${d.exercises.length ? `
        <div class="tbl-wrap"><table class="data">
          <thead><tr><th>练习标题</th><th>知识点</th><th>范围</th><th>截止</th><th>状态 / 成绩</th><th>操作</th></tr></thead>
          <tbody>
            ${d.exercises.map((e) => `<tr>
              <td><b>${esc(e.title)}</b><div class="small muted">${esc(e.case_no)} · ${esc(e.instruction || '')}</div></td>
              <td><span class="tag info">${esc(e.kp_name)}</span></td>
              <td><span class="tag plain">${esc(e.scope)}</span></td>
              <td class="small muted">${fmtDate(e.due_at)}</td>
              <td class="small">${e.done_cnt > 0 ? `<span class="tag success">已完成 ${e.done_cnt} 次</span> 命题 ${e.last_prop_rate ?? '—'}% · 关系 ${e.last_rel_rate ?? '—'}%` : '<span class="tag warning">未完成</span>'}</td>
              <td class="nowrap">
                <button class="btn btn-primary btn-sm start-ex" data-id="${e.exercise_id}">${e.latest_status === 'DRAFT' ? '继续作答' : '开始练习'}</button>
              </td>
            </tr>`).join('')}
          </tbody>
        </table></div>
      ` : renderEmpty('暂无布置的专项练习')}
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h2>自由练习样例库（按薄弱知识点推荐）</h2></div>
        ${d.free_samples.length ? `
          <div class="col" style="gap:8px;">
            ${d.free_samples.map((s) => `
              <div class="cand" style="justify-content:space-between;align-items:center;">
                <div>
                  <b>${esc(s.case_no)}</b> <span class="tag plain">${esc(s.difficulty)}</span>
                  ${s.weak_match_cnt ? `<span class="tag danger">命中 ${s.weak_match_cnt} 个薄弱点</span>` : ''}
                  <div class="small muted2" style="margin-top:2px;">${esc(s.note || s.title)}（命题 ${s.prop_cnt} · 关系 ${s.rel_cnt}）</div>
                </div>
                <button class="btn btn-secondary btn-sm start-free" data-sid="${s.std_id}">自由练习</button>
              </div>
            `).join('')}
          </div>
        ` : renderEmpty('暂无已发布标准样例')}
      </div>

      <div class="card">
        <div class="card-head"><h2>正式标注匿名自查（UC18）</h2><span class="small muted">仅对比本人与定稿，不展示他人</span></div>
        ${d.formal_reviews.length ? `
          <div class="tbl-wrap"><table class="data">
            <thead><tr><th>文书</th><th>命题一致率</th><th>关系一致率</th></tr></thead>
            <tbody>
              ${d.formal_reviews.map((r) => `<tr>
                <td><b>${esc(r.case_no)}</b><div class="small muted">${esc(r.task_name)}</div></td>
                <td>${r.prop_eval_id ? `<a class="tag success" href="#eval/${r.prop_eval_id}">${r.prop_rate ?? '—'}% 查看</a>` : (r.has_prop_sub ? '<span class="muted small">生成中</span>' : '<span class="muted small">未参与</span>')}</td>
                <td>${r.rel_eval_id ? `<a class="tag success" href="#eval/${r.rel_eval_id}">${r.rel_rate ?? '—'}% 查看</a>` : (r.stage !== 'COMPLETED' ? '<span class="muted small">未定稿</span>' : (r.has_rel_sub ? '<span class="muted small">生成中</span>' : '<span class="muted small">未参与</span>'))}</td>
              </tr>`).join('')}
            </tbody>
          </table></div>
        ` : renderEmpty('暂无已定稿的正式自查记录')}
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>最近练习记录（${d.history.length}）</h2></div>
      ${d.history.length ? `
        <div class="tbl-wrap"><table class="data">
          <thead><tr><th>文书</th><th>第几次</th><th>范围</th><th>状态</th><th>命题一致率</th><th>关系一致率</th><th>提交时间</th><th>操作</th></tr></thead>
          <tbody>
            ${d.history.map((h) => `<tr>
              <td><b>${esc(h.case_no)}</b></td>
              <td>#${h.attempt_no}</td>
              <td><span class="tag plain">${esc(h.scope)}</span></td>
              <td>${h.status === 'SUBMITTED' ? `<span class="tag success">已提交</span>${h.is_late ? ' <span class="tag warning">迟交</span>' : ''}` : '<span class="tag warning">草稿</span>'}</td>
              <td>${h.prop_rate !== null && h.prop_rate !== undefined ? `${h.prop_rate}%` : '—'}</td>
              <td>${h.rel_rate !== null && h.rel_rate !== undefined ? `${h.rel_rate}%` : '—'}</td>
              <td class="small muted">${fmtTime(h.submitted_at)}</td>
              <td>${h.status === 'DRAFT' ? `<a class="btn btn-primary btn-sm" href="#attempt/${h.attempt_id}">继续</a>` : (h.eval_id ? `<a class="btn btn-secondary btn-sm" href="#eval/${h.eval_id}">看报告</a>` : '—')}</td>
            </tr>`).join('')}
          </tbody>
        </table></div>
      ` : renderEmpty('尚无练习作答记录')}
    </div>
  `;

  ctx.body.querySelectorAll('.start-ex').forEach((b) => {
    b.onclick = async () => {
      try {
        const r = await api.post('/api/attempts', { exercise_id: Number(b.dataset.id) });
        location.hash = `#attempt/${r.attempt.attempt_id}`;
      } catch (e) { toast(e.message, 'danger'); }
    };
  });
  ctx.body.querySelectorAll('.start-free').forEach((b) => {
    b.onclick = () => {
      openModal({
        title: '选择自由练习范围',
        bodyHtml: `
          <div class="col" style="gap:8px;">
            <button class="btn btn-primary start-scope" data-sc="BOTH">完整练习（先命题 → 核对后切换标准命题 → 再关系）</button>
            <button class="btn btn-secondary start-scope" data-sc="PROP">仅练命题标注</button>
            <button class="btn btn-secondary start-scope" data-sc="REL">仅练关系标注（直接提供标准命题）</button>
          </div>
        `,
        onMount: (m) => {
          m.querySelectorAll('.start-scope').forEach((sb) => {
            sb.onclick = async () => {
              try {
                const r = await api.post('/api/attempts', { std_id: Number(b.dataset.sid), scope: sb.dataset.sc });
                closeModal();
                location.hash = `#attempt/${r.attempt.attempt_id}`;
              } catch (e) { toast(e.message, 'danger'); }
            };
          });
        },
      });
    };
  });
}

export async function renderAttempt(ctx, attemptId) {
  ctx.setHeader('练习工作台', '正在加载…', '', { noPad: true, practice: true });
  let data = await api.get(`/api/attempts/${attemptId}`);
  const att = data.attempt;
  if (att.status === 'SUBMITTED') {
    toast('该次练习已提交，请前往练习中心查看报告', 'info');
    location.hash = '#practice';
    return;
  }

  let cleanup = null;
  const paint = () => {
    if (cleanup) { cleanup(); cleanup = null; }
    const a = data.attempt;
    const inRelPhase = a.scope === 'REL' || (a.scope === 'BOTH' && a.prop_status === 'SUBMITTED');
    ctx.setHeader(
      `练习 · ${a.case_no}`,
      `${a.exercise_title || '自由练习'} · 范围：${a.scope} · 当前：${inRelPhase ? '阶段 2：关系标注（基于标准命题）' : '阶段 1：命题标注'}`,
      `
        ${!inRelPhase && a.scope === 'BOTH'
          ? '<button class="btn btn-primary" id="att-next">提交命题并进入关系阶段</button>'
          : '<button class="btn btn-primary" id="att-submit">提交全部并立即评判</button>'}
        <a class="btn btn-secondary btn-sm" href="#practice">退出</a>
      `,
      { noPad: true, practice: true }
    );
    ctx.body.innerHTML = '<div id="att-wb" style="flex:1;min-height:0;"></div>';
    if (!inRelPhase) {
      const ed = mountPropEditor(ctx.body.querySelector('#att-wb'), {
        reasoningText: a.reasoning_text,
        labels: data.labels,
        initialItems: data.my_props,
        allowPending: true,
        onApplyOp: async (op) => {
          const r = await api.patchSafe(`/api/attempts/${attemptId}/props`, { ops: [op] });
          if (r.queued) { toast('已离线缓存', 'warning'); return null; }
          return r.data.items;
        },
      });
      cleanup = ed.destroy;
      const nextBtn = document.getElementById('att-next');
      if (nextBtn) nextBtn.onclick = async () => {
        try {
          const r = await api.post(`/api/attempts/${attemptId}/submit-prop`, {});
          toast(`命题核对完成（一致率 ${r.prop_rate ?? '—'}%），已切换为标准命题！`, 'success', 4500);
          data = await api.get(`/api/attempts/${attemptId}`);
          paint();
        } catch (e) { toast(e.message, 'danger'); }
      };
    } else {
      mountRelEditor(ctx.body.querySelector('#att-wb'), {
        props: data.std_props,
        initialRels: data.my_rels,
        relTypes: data.rel_types,
        positions: data.positions,
        onApplyOp: async (op) => {
          const r = await api.patchSafe(`/api/attempts/${attemptId}/rels`, { ops: [op] });
          if (r.queued) { toast('已离线缓存', 'warning'); return null; }
          return r.data.rels;
        },
        onAutoLayout: async () => (await api.post(`/api/graph/auto-layout/ATTEMPT/${attemptId}`, {})).positions,
      });
    }
    const subBtn = document.getElementById('att-submit');
    if (subBtn) subBtn.onclick = async () => {
      try {
        const r = await api.post(`/api/attempts/${attemptId}/submit`, {});
        toast('评判完成！', 'success');
        location.hash = `#eval/${r.eval_id}`;
      } catch (e) { toast(e.message, 'danger'); }
    };
  };
  paint();
  return () => { if (cleanup) cleanup(); };
}

export async function renderEvaluation(ctx, evalId) {
  ctx.setHeader('自动比对评判报告', '正在加载…');
  const d = await api.get(`/api/evaluations/${evalId}`);
  const ev = d.evaluation;
  const meta = d.meta || {};
  const diffs = d.diffs || [];
  const isFormal = ev.source_type === 'FORMAL';
  const dtMap = {
    MATCH: ['success', '一致'], LABEL_DIFF: ['danger', '标签错'], SPAN_DIFF: ['warning', '范围偏'],
    MISS: ['danger', '漏标'], EXTRA: ['warning', '多标'],
    REL_TYPE_DIFF: ['danger', '类型错'], REL_ARG_DIFF: ['warning', '前提/结论错'],
  };

  ctx.setHeader(
    `${isFormal ? '正式标注匿名自查' : '练习自动比对报告'} · ${meta.case_no || ''}`,
    `评判时间：${fmtTime(ev.evaluated_at)} · 指南 ${meta.version_no || ''}`,
    `
      <button class="btn btn-secondary btn-sm" id="ev-ask">对差异有疑问？向老师提问</button>
      <a class="btn btn-secondary btn-sm" href="#practice">返回练习中心</a>
    `,
    { practice: !isFormal }
  );

  ctx.body.innerHTML = `
    <div class="stat-row">
      <div class="stat primary"><span class="k">命题一致率</span><span class="v">${ev.prop_rate !== null && ev.prop_rate !== undefined ? `${ev.prop_rate}%` : '—'}</span><span class="s">一致 ÷ (基准 + 多标)</span></div>
      <div class="stat success"><span class="k">关系一致率</span><span class="v">${ev.rel_rate !== null && ev.rel_rate !== undefined ? `${ev.rel_rate}%` : '—'}</span><span class="s">基于标准/定稿命题</span></div>
      <div class="stat"><span class="k">总比对项</span><span class="v">${diffs.length}</span><span class="s">含一致项 ${diffs.filter((x) => x.is_match).length} 条</span></div>
      <div class="stat danger"><span class="k">差异错题数</span><span class="v">${diffs.filter((x) => !x.is_match).length}</span><span class="s">已自动归因知识点</span></div>
    </div>
    <div class="card">
      <div class="card-head">
        <h2>逐项差异明细（差异项优先置顶）</h2>
        <div class="right"><label class="small center muted2" style="cursor:pointer;"><input type="checkbox" id="ev-only-err" /> 仅看差异错题 (${diffs.filter((x) => !x.is_match).length})</label></div>
      </div>
      <div class="tbl-wrap">
        <table class="data">
          <thead><tr><th>类型</th><th>位置/符号</th><th>结果</th><th>标准/定稿</th><th>我的标注</th><th>归因知识点</th><th>原文/提示</th></tr></thead>
          <tbody id="ev-tbody"></tbody>
        </table>
      </div>
    </div>
  `;

  const paintRows = (onlyErr = false) => {
    const shown = onlyErr ? diffs.filter((x) => !x.is_match) : diffs;
    ctx.body.querySelector('#ev-tbody').innerHTML = shown.map((x) => {
      const t = dtMap[x.diff_type] || ['plain', x.diff_type];
      return `<tr>
        <td><span class="tag plain">${x.subject === 'PROP' ? '命题' : '关系'}</span></td>
        <td class="mono small nowrap">${esc(x.ref_notation)}</td>
        <td><span class="tag ${t[0]}">${t[1]}</span></td>
        <td class="small"><b>${esc(x.std_text)}</b></td>
        <td class="small">${esc(x.my_text)}</td>
        <td class="small"><span class="tag info">${esc(x.kp_name)}</span></td>
        <td class="small muted2">${esc((x.quote_snippet || '').slice(0, 60))}${x.hint ? `<div style="color:var(--warning);">${esc(x.hint)}</div>` : ''}</td>
      </tr>`;
    }).join('') || `<tr><td colspan="7">${renderEmpty('全部完全一致，没有差异项！')}</td></tr>`;
  };
  paintRows(false);
  ctx.body.querySelector('#ev-only-err').onchange = (e) => paintRows(e.target.checked);

  document.getElementById('ev-ask').onclick = () => {
    openModal({
      title: '向教师提交差异疑问',
      bodyHtml: `<textarea class="inp" id="aq-txt" rows="4" placeholder="请说明对哪条差异结果有疑问…"></textarea>`,
      footHtml: `<button class="btn btn-secondary" id="aq-no">取消</button><button class="btn btn-primary" id="aq-ok">发送提问</button>`,
      onMount: (m) => {
        m.querySelector('#aq-no').onclick = closeModal;
        m.querySelector('#aq-ok').onclick = async () => {
          try { await api.post(`/api/evaluations/${evalId}/question`, { content: m.querySelector('#aq-txt').value }); toast('提问已发送，教师回复后会通知您', 'success'); closeModal(); }
          catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };
}

export async function renderMastery(ctx) {
  ctx.setHeader('个人知识点掌握度', '基于最近 10 次练习作答滑动窗口计算；不足 3 处显示为「样本不足」', '<a class="btn btn-primary btn-sm" href="#practice">去练习巩固</a>');
  const d = await api.get('/api/mastery/me');
  const items = d.items || [];
  const lvMap = {
    MASTERED: ['success', '已掌握 (≥80%)'],
    FAIR: ['warning', '一般 (50–79%)'],
    WEAK: ['danger', '薄弱 (<50%)'],
    INSUFFICIENT: ['plain', '样本不足 (<3)'],
  };
  ctx.body.innerHTML = `
    <div class="stat-row">
      <div class="stat success"><span class="k">已掌握</span><span class="v">${items.filter((x) => x.level === 'MASTERED').length}</span></div>
      <div class="stat warning"><span class="k">一般</span><span class="v">${items.filter((x) => x.level === 'FAIR').length}</span></div>
      <div class="stat danger"><span class="k">薄弱</span><span class="v">${items.filter((x) => x.level === 'WEAK').length}</span></div>
      <div class="stat"><span class="k">样本不足</span><span class="v">${items.filter((x) => x.level === 'INSUFFICIENT').length}</span></div>
    </div>
    <div class="card">
      <div class="tbl-wrap"><table class="data">
        <thead><tr><th>知识点</th><th>模块</th><th>近 10 次（对/总）</th><th>累计</th><th>掌握率</th><th>等级</th></tr></thead>
        <tbody>
          ${items.map((x) => {
            const t = lvMap[x.level] || ['plain', x.level];
            const pct = x.master_rate ?? 0;
            return `<tr>
              <td><b>${esc(x.name)}</b> <span class="mono muted">${esc(x.kp_code)}</span></td>
              <td><span class="tag plain">${esc(x.module)}</span></td>
              <td class="small">${x.window_correct_cnt} / ${x.window_cnt}</td>
              <td class="small muted">${x.total_cnt}</td>
              <td style="min-width:140px;">${x.master_rate !== null && x.master_rate !== undefined ? `<div class="between small"><b>${x.master_rate}%</b></div><div class="bar"><i class="${t[0]}" style="width:${pct}%"></i></div>` : '<span class="muted small">—</span>'}</td>
              <td><span class="tag ${t[0]}">${t[1]}</span></td>
            </tr>`;
          }).join('')}
        </tbody>
      </table></div>
    </div>
  `;
}
