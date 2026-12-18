/**
 * 正式命题标注页与正式关系标注页（UC06 / UC07）。
 */
import { api } from '../api.js';
import { closeModal, confirmModal, esc, openModal, renderStepper, toast } from '../ui.js';
import { mountPropEditor } from './prop_editor.js';
import { mountRelEditor } from './rel_editor.js';

export async function renderAnnotateProp(ctx, tcId) {
  ctx.setHeader('命题标注工作台', '正在加载…', '', { noPad: true });
  ctx.body.innerHTML = '<div style="padding:24px;" class="muted">正在加载文书与指南…</div>';
  const data = await api.get(`/api/tc/${tcId}/props`);
  const tc = data.task_case;
  let version = data.annotation.version;
  const readonly = data.readonly;

  ctx.setHeader(
    `命题标注 · ${tc.case_no}`,
    `${tc.task_name} · 指南 ${tc.version_no} · 仅本人可见（盲标隔离）`,
    readonly
      ? `<span class="tag plain">已锁定（只读）</span><a class="btn btn-secondary btn-sm" href="#dashboard">返回</a>`
      : `<button class="btn btn-primary" id="ap-submit">提交命题标注</button><a class="btn btn-secondary btn-sm" href="#dashboard">返回</a>`,
    { noPad: true }
  );

  ctx.body.innerHTML = `
    <div style="padding:12px 24px 0;">${renderStepper(tc.stage, readonly ? '已提交或已进入后续阶段' : '改动自动保存，支持断网离线缓存')}</div>
    <div id="ap-wb" style="flex:1;min-height:0;"></div>
  `;

  const editor = mountPropEditor(ctx.body.querySelector('#ap-wb'), {
    reasoningText: tc.reasoning_text,
    fullText: tc.full_text,
    labels: data.labels,
    initialItems: data.items,
    readonly,
    allowPending: true,
    onApplyOp: async (op) => {
      const res = await api.patchSafe(`/api/tc/${tcId}/props`, { version, ops: [op] });
      if (res.queued) {
        toast('当前离线，改动已暂存浏览器队列，恢复网络后自动同步。', 'warning');
        return null;
      }
      version = res.data.version;
      return res.data.items;
    },
  });

  const subBtn = document.getElementById('ap-submit');
  if (subBtn) {
    subBtn.onclick = async () => {
      const ok = await confirmModal({
        title: '确认提交命题标注',
        message: '提交后本份命题标注将被锁定，不可再修改。\n若同组全部标注员均已提交，文书将自动进入「待命题裁定」。',
        confirmText: '确认提交',
      });
      if (!ok) return;
      try {
        const res = await api.post(`/api/tc/${tcId}/props/submit`, { version });
        toast(res.message, 'success', 4500);
        ctx.reload();
      } catch (err) {
        if (err.data?.pending_ids?.length) {
          editor.setPendingIds(err.data.pending_ids);
        }
        toast(err.message, 'danger', 4500);
      }
    };
  }
  return () => editor.destroy();
}

export async function renderAnnotateRel(ctx, tcId) {
  ctx.setHeader('关系标注工作台', '正在加载…', '', { noPad: true });
  ctx.body.innerHTML = '<div style="padding:24px;" class="muted">正在加载定稿命题与关系草稿…</div>';
  const data = await api.get(`/api/tc/${tcId}/rels`);
  const tc = data.task_case;
  const arId = data.annotation.ar_id;
  let version = data.annotation.version;
  const readonly = data.readonly;

  ctx.setHeader(
    `关系标注 · ${tc.case_no}`,
    `${tc.task_name} · 指南 ${tc.version_no} · 裁定者：${tc.judge_name || '未指定'}`,
    `
      <button class="btn btn-secondary btn-sm" id="ar-msg">给裁定者留言</button>
      ${readonly
        ? '<span class="tag plain">已锁定（只读）</span>'
        : '<button class="btn btn-primary" id="ar-submit">提交关系标注</button>'}
      <a class="btn btn-secondary btn-sm" href="#dashboard">返回</a>
    `,
    { noPad: true }
  );

  ctx.body.innerHTML = `
    <div style="padding:12px 24px 0;">${renderStepper(tc.stage, '基于已定稿命题构建论证图，布局自动保存')}</div>
    <div id="ar-wb" style="flex:1;min-height:0;"></div>
  `;

  const editor = mountRelEditor(ctx.body.querySelector('#ar-wb'), {
    props: data.props,
    initialRels: data.rels,
    relTypes: data.rel_types,
    positions: data.positions,
    readonly,
    onApplyOp: async (op) => {
      const res = await api.patchSafe(`/api/tc/${tcId}/rels`, { version, ops: [op] });
      if (res.queued) {
        toast('当前离线，改动已暂存浏览器队列。', 'warning');
        return null;
      }
      version = res.data.version;
      return res.data.rels;
    },
    onSaveLayout: async (pos) => {
      try { await api.put(`/api/graph/layout/REL/${arId}`, { positions: pos }); } catch (_) {}
    },
    onAutoLayout: async () => {
      const r = await api.post(`/api/graph/auto-layout/REL/${arId}`, {});
      return r.positions;
    },
  });

  document.getElementById('ar-msg').onclick = () => {
    openModal({
      title: '给裁定者留言',
      bodyHtml: `<textarea class="inp" id="rm-txt" rows="4" placeholder="如：对第 6、7 号命题之间的反对方向有疑问…"></textarea>`,
      footHtml: `<button class="btn btn-secondary" id="rm-no">取消</button><button class="btn btn-primary" id="rm-ok">发送留言</button>`,
      onMount: (m) => {
        m.querySelector('#rm-no').onclick = closeModal;
        m.querySelector('#rm-ok').onclick = async () => {
          try {
            await api.post(`/api/tc/${tcId}/message`, { content: m.querySelector('#rm-txt').value });
            toast('留言已发送给裁定者', 'success');
            closeModal();
          } catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };

  const subBtn = document.getElementById('ar-submit');
  if (subBtn) {
    subBtn.onclick = async () => {
      const rels = editor.getRels();
      const used = new Set();
      rels.forEach((r) => {
        (r.premise_prop_ids || []).forEach((id) => used.add(id));
        if (r.target_prop_id) used.add(r.target_prop_id);
      });
      const isolated = data.props.filter((p) => !used.has(p.item_id)).map((p) => `#${p.seq_no}`);
      const warn = isolated.length ? `提示：命题 ${isolated.join('、')} 尚未参与任何关系。\n\n` : '';
      const ok = await confirmModal({
        title: '确认提交关系标注',
        message: `${warn}提交后将锁定本份关系标注；全员提交后自动进入「待关系裁定」。`,
        confirmText: '确认提交',
      });
      if (!ok) return;
      try {
        const res = await api.post(`/api/tc/${tcId}/rels/submit`, { version });
        toast(res.message, 'success', 4500);
        ctx.reload();
      } catch (err) { toast(err.message, 'danger', 4500); }
    };
  }
}
