/**
 * 裁定队列、命题/关系裁定工作台、待专家裁决清单（UC12 / UC13）。
 */
import { api } from '../api.js';
import { ArgumentGraph, quickAutoLayout } from '../graph.js';
import {
  apiUrl,
  closeModal,
  confirmModal,
  esc,
  fmtDate,
  fmtTime,
  openLabelHelpDrawer,
  openModal,
  renderEmpty,
  renderStepper,
  stageTag,
  toast,
  toneOf,
} from '../ui.js';

export async function renderJudgeQueue(ctx) {
  ctx.setHeader('裁定队列', '处理已完成多人提交的命题与关系分歧', '<a class="btn btn-secondary btn-sm" href="#experts">待专家裁决清单</a>');
  const res = await api.get('/api/adjudication/queue');
  const items = res.items || [];
  if (!items.length) {
    ctx.body.innerHTML = `<div class="card">${renderEmpty('暂无裁定文书')}</div>`;
    return;
  }
  ctx.body.innerHTML = `
    <div class="card">
      <div class="tbl-wrap">
        <table class="data">
          <thead><tr><th>案号 / 标题</th><th>所属任务</th><th>指南</th><th>阶段</th><th>标注人数</th><th>待专家</th><th>截止</th><th>操作</th></tr></thead>
          <tbody>
            ${items.map((x) => {
              let btns = '';
              if (x.stage === 'WAIT_PROP_JUDGE') btns = `<a class="btn btn-primary btn-sm" href="#adjudicate-prop/${x.tc_id}">命题裁定</a>`;
              else if (x.stage === 'WAIT_REL_JUDGE') btns = `<a class="btn btn-primary btn-sm" href="#adjudicate-rel/${x.tc_id}">关系裁定</a>`;
              else btns = `<a class="btn btn-secondary btn-sm" href="#adjudicate-prop/${x.tc_id}">看命题</a> <a class="btn btn-secondary btn-sm" href="#adjudicate-rel/${x.tc_id}">看关系</a>`;
              return `<tr>
                <td><b>${esc(x.case_no)}</b><div class="small muted">${esc(x.title)}</div></td>
                <td>${esc(x.task_name)}</td>
                <td><span class="tag plain">${esc(x.version_no)}</span></td>
                <td>${stageTag(x.stage)}</td>
                <td>${x.assignee_cnt} 人</td>
                <td>${x.open_expert_cnt ? `<span class="tag danger">${x.open_expert_cnt}</span>` : '0'}</td>
                <td class="small muted">${fmtDate(x.deadline)}</td>
                <td class="nowrap">${btns}</td>
              </tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

export async function renderAdjudicate(ctx, tcId, stage) {
  const isProp = stage === 'PROP';
  ctx.setHeader(isProp ? '命题裁定' : '关系裁定', '正在加载比对视图…');
  let data = await api.get(`/api/tc/${tcId}/adjudicate/${stage}`);
  let onlyDiff = false;
  let showCandidates = true;

  const paint = () => {
    const tc = data.task_case;
    const ro = data.readonly;
    const anns = data.annotators || [];
    const groups = data.groups || [];
    const decs = data.decisions || {};
    const openExps = (data.experts || []).filter((e) => e.status === 'OPEN');
    const resolvedCnt = groups.filter((g) => decs[g.group_key] && decs[g.group_key].decision !== 'EXPERT').length;

    ctx.setHeader(
      `${isProp ? '命题裁定' : '关系裁定'} · ${tc.case_no}`,
      `${tc.task_name} · 指南 ${tc.version_no} · 裁定进度 ${resolvedCnt}/${groups.length}`,
      `
        <button class="btn btn-ghost btn-sm" id="adj-help">指南速查</button>
        <button class="btn btn-secondary btn-sm" id="adj-fb">指南反馈</button>
        ${!ro ? `
          <button class="btn btn-secondary btn-sm" id="adj-adopt-all">采纳全部一致项</button>
          <button class="btn btn-primary" id="adj-submit">提交${isProp ? '命题' : '关系'}定稿</button>
        ` : '<span class="tag success">已定稿（只读快照）</span>'}
        <a class="btn btn-secondary btn-sm" href="#judge-queue">返回</a>
      `
    );

    const shown = onlyDiff ? groups.filter((g) => !g.unanimous) : groups;
    const cardsHtml = shown.map((g) => {
      const dec = decs[g.group_key];
      const exp = openExps.find((e) => e.group_key === g.group_key);
      const cls = ['judge-group', exp ? 'expert' : (g.unanimous ? 'unanimous' : 'conflict'), dec ? 'decided' : ''].join(' ');
      let statusTag = '<span class="tag plain">待裁定</span>';
      if (exp) statusTag = '<span class="tag danger">已挂起 · 待专家裁决</span>';
      else if (dec) {
        const m = { ADOPT: ['success', '已采纳'], REDO: ['info', '已重标'], REJECT: ['danger', '已舍弃'], EXPERT: ['danger', '待专家'] }[dec.decision] || ['plain', dec.decision];
        statusTag = `<span class="tag ${m[0]}">${m[1]}${dec.payload?.label_id ? '' : ''}</span>`;
      }

      if (isProp) {
        const cols = anns.map((a) => {
          const e = g.entries[String(a.user_id)];
          if (!e) return `<div class="cand"><div class="meta"><div class="who">${esc(a.name)}</div><div class="val muted">未标注</div></div></div>`;
          const picked = dec && dec.decision === 'ADOPT' && (dec.adopted_user_ids || []).includes(a.user_id);
          return `
            <div class="cand ${picked ? 'picked' : ''}" style="flex-direction:column;gap:4px;">
              <div class="between" style="width:100%;">
                <b class="small">${esc(a.name)}</b>
                <span class="tag ${toneOf(e.root_code || e.label_code)}">${esc(e.label_code)} ${esc(e.label_name)}</span>
              </div>
              <div class="small muted mono">[${e.char_start}, ${e.char_end}) ${e.item_kind === 'NON_ARG' ? '非论证' : '命题'}</div>
              <div class="small muted2">${esc(e.quote)}</div>
              ${!ro && !exp ? `<button class="btn btn-secondary btn-sm adopt-prop" data-gk="${esc(g.group_key)}" data-uid="${a.user_id}" style="margin-top:4px;align-self:flex-end;">采纳此项</button>` : ''}
            </div>
          `;
        }).join('');
        const redoLb = dec?.decision === 'REDO' ? data.labels.find((l) => l.label_id === dec.payload?.label_id) : null;
        return `
          <div class="${cls}">
            <div class="between">
              <div class="center">
                ${g.unanimous ? '<span class="tag success">全体一致</span>' : '<span class="tag warning">存在分歧</span>'}
                <span class="mono muted">${esc(g.group_key)}</span>
                ${statusTag}
                ${redoLb ? `<span class="tag ${toneOf(redoLb.root_code)}">重标为：${esc(redoLb.code)} ${esc(redoLb.name)}</span>` : ''}
              </div>
              ${!ro && !exp ? `
                <div class="center">
                  <button class="btn btn-secondary btn-sm redo-prop" data-gk="${esc(g.group_key)}">重标/改范围</button>
                  <button class="btn btn-danger btn-sm reject-item" data-gk="${esc(g.group_key)}">舍弃</button>
                  <button class="btn btn-ghost btn-sm refer-exp" data-gk="${esc(g.group_key)}">转专家</button>
                </div>
              ` : ''}
            </div>
            <div style="font-size:13px;background:var(--bg);padding:8px 12px;border-radius:6px;">${esc(g.quote)}</div>
            <div class="grid-${Math.min(3, Math.max(1, anns.length))}" style="gap:8px;">${cols}</div>
          </div>
        `;
      } else {
        const supNames = anns.filter((a) => g.supporters.includes(a.user_id)).map((a) => a.name);
        return `
          <div class="${cls}">
            <div class="between">
              <div class="center">
                ${g.unanimous ? '<span class="tag success">全体一致</span>' : '<span class="tag warning">分歧关系</span>'}
                <span class="tag info mono">${esc(g.notation)}</span>
                ${statusTag}
                <span class="small muted2">支持者：${esc(supNames.join('、') || '无')}（${supNames.length}/${anns.length}）</span>
              </div>
              ${!ro && !exp ? `
                <div class="center">
                  <button class="btn btn-primary btn-sm adopt-rel" data-gk="${esc(g.group_key)}">采纳</button>
                  <button class="btn btn-danger btn-sm reject-item" data-gk="${esc(g.group_key)}">舍弃</button>
                  <button class="btn btn-ghost btn-sm refer-exp" data-gk="${esc(g.group_key)}">转专家</button>
                </div>
              ` : ''}
            </div>
          </div>
        `;
      }
    }).join('');

    ctx.body.innerHTML = `
      ${renderStepper(tc.stage, openExps.length ? `有 ${openExps.length} 条挂起待专家裁决（结案前禁止定稿）` : `已裁定 ${resolvedCnt} / ${groups.length}`)}
      ${data.messages?.length ? `
        <div class="notice info">
          <b>标注员留言（${data.messages.length}）：</b>
          ${data.messages.map((m) => `<span>${esc(m.sender_name)}：「${esc(m.content)}」</span>`).join('　')}
        </div>
      ` : ''}
      ${!isProp ? `
        <div class="card">
          <div class="card-head">
            <h2>关系结构预览图</h2>
            <div class="right">
              ${!ro ? `<label class="small center muted2" style="cursor:pointer;"><input type="checkbox" id="adj-show-cand" ${showCandidates ? 'checked' : ''} /> 同时以半透明预览未裁定候选关系</label>` : '<span class="small muted">最终定稿关系快照</span>'}
            </div>
          </div>
          <div id="adj-graph" style="height:290px;"></div>
        </div>
      ` : ''}
      <div class="between">
        <div class="center">
          <label class="center small" style="cursor:pointer;"><input type="checkbox" id="adj-only-diff" ${onlyDiff ? 'checked' : ''} /> 仅看分歧项（${groups.filter((g) => !g.unanimous).length}）</label>
        </div>
        <span class="small muted">共 ${groups.length} 个候选组，其中一致 ${groups.filter((g) => g.unanimous).length} 项</span>
      </div>
      <div class="col" style="gap:12px;">${cardsHtml || renderEmpty('没有符合筛选条件的候选组')}</div>
    `;

    if (!isProp) {
      let previewRels = [];
      if (ro && data.final_rels?.length) {
        previewRels = data.final_rels;
      } else {
        const gkToTmpId = {};
        let tid = 1;
        groups.forEach((gr) => {
          const d = decs[gr.group_key];
          if ((d && (d.decision === 'ADOPT' || d.decision === 'REDO')) || (!d && showCandidates)) {
            gkToTmpId[gr.group_key] = tid++;
          }
        });
        groups.forEach((gr) => {
          const d = decs[gr.group_key];
          if (d && (d.decision === 'ADOPT' || d.decision === 'REDO')) {
            const p = d.payload || {};
            previewRels.push({
              rel_id: gkToTmpId[gr.group_key], rel_code: p.rel_code,
              premise_prop_ids: p.premise_prop_ids || [], target_type: p.target_type,
              target_prop_id: p.target_prop_id,
              target_rel_id: p.target_group_key ? gkToTmpId[p.target_group_key] : null,
              notation: p.notation || gr.notation, _ghost: false,
            });
          } else if (!d && showCandidates) {
            const p = gr.payload || {};
            previewRels.push({
              rel_id: gkToTmpId[gr.group_key], rel_code: p.rel_code,
              premise_prop_ids: p.premise_prop_ids || [], target_type: p.target_type,
              target_prop_id: p.target_prop_id,
              target_rel_id: p.target_group_key ? gkToTmpId[p.target_group_key] : null,
              notation: gr.notation, _ghost: true,
            });
          }
        });
      }
      const positions = quickAutoLayout(data.props || [], previewRels);
      const g = new ArgumentGraph(ctx.body.querySelector('#adj-graph'), { readonly: true });
      g.setData({ props: data.props || [], rels: previewRels, positions, fit: true });
      const sc = ctx.body.querySelector('#adj-show-cand');
      if (sc) sc.onchange = (e) => { showCandidates = e.target.checked; paint(); };
    }

    document.getElementById('adj-help').onclick = () => openLabelHelpDrawer(data.labels);
    document.getElementById('adj-fb').onclick = () => {
      openModal({
        title: '提交标注指南修订反馈',
        bodyHtml: `<textarea class="inp" id="gfb-txt" rows="4" placeholder="记录裁定中发现的指南歧义或边界补充建议…"></textarea>`,
        footHtml: `<button class="btn btn-secondary" id="gfb-no">取消</button><button class="btn btn-primary" id="gfb-ok">提交反馈</button>`,
        onMount: (m) => {
          m.querySelector('#gfb-no').onclick = closeModal;
          m.querySelector('#gfb-ok').onclick = async () => {
            try {
              await api.post(`/api/tc/${tcId}/guide-feedback`, { content: m.querySelector('#gfb-txt').value });
              toast('指南反馈已记录', 'success');
              closeModal();
            } catch (e) { toast(e.message, 'danger'); }
          };
        },
      });
    };
    ctx.body.querySelector('#adj-only-diff').onchange = (e) => { onlyDiff = e.target.checked; paint(); };

    const reload = async () => {
      data = await api.get(`/api/tc/${tcId}/adjudicate/${stage}`);
      paint();
    };

    const adoptAllBtn = document.getElementById('adj-adopt-all');
    if (adoptAllBtn) {
      adoptAllBtn.onclick = async () => {
        try {
          const r = await api.post(`/api/tc/${tcId}/adjudicate/${stage}/adopt-all`, {});
          toast(`已一键采纳 ${r.adopted} 个全体一致项`, 'success');
          await reload();
        } catch (e) { toast(e.message, 'danger'); }
      };
    }

    const submitBtn = document.getElementById('adj-submit');
    if (submitBtn) {
      submitBtn.onclick = async () => {
        const ok = await confirmModal({
          title: `确认提交${isProp ? '命题' : '关系'}定稿`,
          message: '定稿后将生成只读快照（数据库触发器强制冻结不可回退），确认提交吗？',
          confirmText: '确认定稿',
        });
        if (!ok) return;
        try {
          const r = await api.post(`/api/tc/${tcId}/adjudicate/${stage}/submit`, {});
          toast(r.message, 'success', 4500);
          await reload();
        } catch (e) { toast(e.message, 'danger', 4500); }
      };
    }

    ctx.body.querySelectorAll('.adopt-prop').forEach((b) => {
      b.onclick = async () => {
        const g = groups.find((x) => x.group_key === b.dataset.gk);
        const e = g.entries[b.dataset.uid];
        const sameUids = Object.values(g.entries)
          .filter((x) => x.item_kind === e.item_kind && x.char_start === e.char_start && x.char_end === e.char_end && x.label_id === e.label_id)
          .map((x) => x.user_id);
        try {
          await api.post(`/api/tc/${tcId}/adjudicate/PROP/decision`, {
            group_key: g.group_key,
            decision: 'ADOPT',
            adopted_user_ids: sameUids,
            payload: { item_kind: e.item_kind, char_start: e.char_start, char_end: e.char_end, label_id: e.label_id, source_type: g.unanimous ? 'UNANIMOUS' : 'ADOPTED' },
          });
          toast('已采纳', 'success');
          await reload();
        } catch (err) { toast(err.message, 'danger'); }
      };
    });

    ctx.body.querySelectorAll('.adopt-rel').forEach((b) => {
      b.onclick = async () => {
        const g = groups.find((x) => x.group_key === b.dataset.gk);
        try {
          await api.post(`/api/tc/${tcId}/adjudicate/REL/decision`, {
            group_key: g.group_key,
            decision: 'ADOPT',
            adopted_user_ids: g.supporters,
            payload: { ...g.payload, source_type: g.unanimous ? 'UNANIMOUS' : 'ADOPTED' },
          });
          toast('已采纳关系', 'success');
          await reload();
        } catch (err) { toast(err.message, 'danger'); }
      };
    });

    ctx.body.querySelectorAll('.redo-prop').forEach((b) => {
      b.onclick = () => {
        const g = groups.find((x) => x.group_key === b.dataset.gk);
        const leafLabels = data.labels.filter((l) => l.is_leaf);
        openModal({
          title: `重标 / 调整范围 · ${g.group_key}`,
          bodyHtml: `
            <div class="field-row">
              <div class="field"><label>起始字符偏移</label><input class="inp" type="number" id="rd-s" value="${g.char_start}" /></div>
              <div class="field"><label>结束字符偏移</label><input class="inp" type="number" id="rd-e" value="${g.char_end}" /></div>
            </div>
            <div class="field">
              <label>目标标签（仅叶子标签）</label>
              <select class="inp" id="rd-lbl">
                ${leafLabels.map((l) => `<option value="${l.label_id}" data-kind="${l.category}">[${l.category === 'NON_ARG' ? '非论证' : '命题'}] ${esc(l.code)} ${esc(l.name)}</option>`).join('')}
              </select>
            </div>
            <div class="field"><label>裁定理由</label><textarea class="inp" id="rd-rsn" rows="3" placeholder="说明重标依据…"></textarea></div>
          `,
          footHtml: `<button class="btn btn-secondary" id="rd-no">取消</button><button class="btn btn-primary" id="rd-ok">保存重标</button>`,
          onMount: (m) => {
            m.querySelector('#rd-no').onclick = closeModal;
            m.querySelector('#rd-ok').onclick = async () => {
              const sel = m.querySelector('#rd-lbl');
              const opt = sel.options[sel.selectedIndex];
              try {
                await api.post(`/api/tc/${tcId}/adjudicate/PROP/decision`, {
                  group_key: g.group_key,
                  decision: 'REDO',
                  reason: m.querySelector('#rd-rsn').value,
                  payload: {
                    item_kind: opt.dataset.kind,
                    char_start: Number(m.querySelector('#rd-s').value),
                    char_end: Number(m.querySelector('#rd-e').value),
                    label_id: Number(sel.value),
                    source_type: 'JUDGE_REDO',
                  },
                });
                toast('重标决定已保存', 'success');
                closeModal();
                await reload();
              } catch (err) { toast(err.message, 'danger'); }
            };
          },
        });
      };
    });

    ctx.body.querySelectorAll('.reject-item').forEach((b) => {
      b.onclick = async () => {
        try {
          await api.post(`/api/tc/${tcId}/adjudicate/${stage}/decision`, { group_key: b.dataset.gk, decision: 'REJECT', reason: '裁定舍弃' });
          toast('已标记为舍弃', 'info');
          await reload();
        } catch (err) { toast(err.message, 'danger'); }
      };
    });

    ctx.body.querySelectorAll('.refer-exp').forEach((b) => {
      b.onclick = () => {
        const g = groups.find((x) => x.group_key === b.dataset.gk);
        openModal({
          title: `提交专家合议 · ${g.group_key}`,
          bodyHtml: `<textarea class="inp" id="ex-desc" rows="4" placeholder="请描述核心分歧与各标注员观点…"></textarea>`,
          footHtml: `<button class="btn btn-secondary" id="ex-no">取消</button><button class="btn btn-danger" id="ex-ok">挂起并转专家</button>`,
          onMount: (m) => {
            m.querySelector('#ex-no').onclick = closeModal;
            m.querySelector('#ex-ok').onclick = async () => {
              const votes = {};
              if (isProp) anns.forEach((a) => { const e = g.entries[String(a.user_id)]; votes[a.name] = e ? e.label_code : '未标'; });
              else anns.forEach((a) => { votes[a.name] = g.supporters.includes(a.user_id) ? g.notation : '未标'; });
              try {
                await api.post(`/api/tc/${tcId}/adjudicate/${stage}/expert`, {
                  group_key: g.group_key,
                  description: m.querySelector('#ex-desc').value,
                  snapshot: { quote: g.quote || g.notation, votes },
                });
                toast('已挂起至待专家裁决清单', 'warning');
                closeModal();
                await reload();
              } catch (err) { toast(err.message, 'danger'); }
            };
          },
        });
      };
    });
  };

  paint();
}

export async function renderExperts(ctx) {
  ctx.setHeader(
    '待专家裁决清单',
    '挂起分歧在专家合议结案或撤回前将阻断对应文书定稿',
    `<a class="btn btn-secondary btn-sm" href="${apiUrl('/api/experts/export?status=OPEN')}">导出 Word 清单</a>`
  );
  const res = await api.get('/api/experts');
  const items = res.items || [];
  if (!items.length) {
    ctx.body.innerHTML = `<div class="card">${renderEmpty('暂无待专家裁决记录')}</div>`;
    return;
  }
  ctx.body.innerHTML = `
    <div class="col" style="gap:12px;">
      ${items.map((e) => {
        const stTag = { OPEN: ['danger', '待合议'], RESOLVED: ['success', '已结案'], WITHDRAWN: ['plain', '已撤回'] }[e.status] || ['plain', e.status];
        const snap = e.snapshot || {};
        return `
          <div class="card">
            <div class="between">
              <div class="center">
                <span class="tag ${stTag[0]}">${stTag[1]}</span>
                <b>${esc(e.case_no)}</b>
                <span class="tag plain">${e.stage === 'PROP' ? '命题阶段' : '关系阶段'}</span>
                <span class="mono muted">${esc(e.group_key)}</span>
              </div>
              <span class="small muted">提请人：${esc(e.creator_name || '—')} · ${fmtTime(e.created_at)}</span>
            </div>
            <div style="font-size:13px;"><b>分歧说明：</b>${esc(e.description)}</div>
            ${snap.quote ? `<div class="small muted2" style="background:var(--bg);padding:8px 10px;border-radius:6px;">${esc(snap.quote)}</div>` : ''}
            ${snap.votes ? `<div class="wrap">${Object.entries(snap.votes).map(([k, v]) => `<span class="tag plain">${esc(k)}：${esc(v)}</span>`).join('')}</div>` : ''}
            ${e.status === 'RESOLVED' ? `<div class="notice success small"><b>专家结论（${esc(e.experts)}）：</b>${esc(e.reason)}</div>` : ''}
            <div class="between">
              <a class="btn btn-secondary btn-sm" href="#adjudicate-${e.stage.toLowerCase()}/${e.tc_id}">前往裁定页</a>
              ${e.status === 'OPEN' ? `
                <div class="center">
                  <button class="btn btn-secondary btn-sm exp-withdraw" data-id="${e.ec_id}">撤回挂起</button>
                  <button class="btn btn-primary btn-sm exp-resolve" data-id="${e.ec_id}" data-stage="${e.stage}" data-gvid="${e.guide_version_id}" data-gk="${esc(e.group_key)}">录入合议结论</button>
                </div>
              ` : ''}
            </div>
          </div>
        `;
      }).join('')}
    </div>
  `;

  ctx.body.querySelectorAll('.exp-withdraw').forEach((b) => {
    b.onclick = async () => {
      try {
        await api.post(`/api/experts/${b.dataset.id}/resolve`, { action: 'WITHDRAW' });
        toast('已撤回挂起', 'info');
        ctx.reload();
      } catch (err) { toast(err.message, 'danger'); }
    };
  });
  ctx.body.querySelectorAll('.exp-resolve').forEach((b) => {
    b.onclick = () => {
      openModal({
        title: `录入专家合议结论 · ${b.dataset.gk}`,
        bodyHtml: `
          <div class="field"><label>参与专家</label><input class="inp" id="er-exp" placeholder="如：王教授、刘教授、陈老师" /></div>
          <div class="field">
            <label>处理方式</label>
            <select class="inp" id="er-dec">
              <option value="REDO">结案并返回裁定页按结论采纳/重标</option>
              <option value="REJECT">专家判定舍弃该候选组</option>
            </select>
          </div>
          <div class="field"><label>合议结论与理由（必填）</label><textarea class="inp" id="er-rsn" rows="4" placeholder="详细说明法理依据…"></textarea></div>
        `,
        footHtml: `<button class="btn btn-secondary" id="er-no">取消</button><button class="btn btn-primary" id="er-ok">确认结案</button>`,
        onMount: (m) => {
          m.querySelector('#er-no').onclick = closeModal;
          m.querySelector('#er-ok').onclick = async () => {
            try {
              await api.post(`/api/experts/${b.dataset.id}/resolve`, {
                action: 'RESOLVE',
                decision: m.querySelector('#er-dec').value,
                experts: m.querySelector('#er-exp').value,
                reason: m.querySelector('#er-rsn').value,
              });
              toast('专家结论已录入', 'success');
              closeModal();
              ctx.reload();
            } catch (err) { toast(err.message, 'danger'); }
          };
        },
      });
    };
  });
}
