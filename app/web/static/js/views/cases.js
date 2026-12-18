/**
 * 裁判文书库：批量上传（PDF/DOCX/TXT）、粘贴新建、裁判理由范围调整与确认入库（UC03）。
 */
import { api } from '../api.js';
import { closeModal, confirmModal, esc, fmtDate, openModal, renderEmpty, toast } from '../ui.js';

export async function renderCases(ctx) {
  ctx.setHeader(
    '裁判文书库',
    '支持 PDF / DOCX / TXT 批量提取与粘贴录入；确认入库后裁判理由字符偏移锁定',
    `
      <button class="btn btn-secondary btn-sm" id="cs-paste">粘贴新建文书</button>
      <button class="btn btn-primary btn-sm" id="cs-upload">批量上传文件</button>
    `
  );

  let q = '', status = '';
  const load = async () => {
    const res = await api.get(`/api/cases?q=${encodeURIComponent(q)}&status=${encodeURIComponent(status)}&page_size=100`);
    const items = res.items || [];
    const pendingIds = items.filter((x) => x.status === 'PENDING').map((x) => x.case_id);
    const stTag = { PENDING: ['warning', '待确认'], UNASSIGNED: ['info', '待分配'], ASSIGNED: ['success', '已分配'] };

    ctx.body.innerHTML = `
      <div class="card">
        <div class="between" style="flex-wrap:wrap;gap:8px;">
          <div class="center" style="flex:1;min-width:280px;">
            <input class="inp" id="cs-q" placeholder="搜索案号、标题、法院…" value="${esc(q)}" style="max-width:280px;" />
            <select class="inp" id="cs-st" style="max-width:140px;">
              <option value="">全部状态</option>
              <option value="PENDING" ${status === 'PENDING' ? 'selected' : ''}>待确认</option>
              <option value="UNASSIGNED" ${status === 'UNASSIGNED' ? 'selected' : ''}>待分配</option>
              <option value="ASSIGNED" ${status === 'ASSIGNED' ? 'selected' : ''}>已分配</option>
            </select>
            <button class="btn btn-secondary btn-sm" id="cs-search">查询</button>
          </div>
          ${pendingIds.length ? `<button class="btn btn-primary btn-sm" id="cs-confirm-all">一键确认入库（${pendingIds.length}）</button>` : ''}
        </div>
        ${items.length ? `
          <div class="tbl-wrap">
            <table class="data">
              <thead><tr><th>案号 / 标题</th><th>案由</th><th>法院</th><th>裁判日期</th><th>字数</th><th>状态</th><th>操作</th></tr></thead>
              <tbody>
                ${items.map((c) => {
                  const t = stTag[c.status] || ['plain', c.status];
                  return `<tr>
                    <td><b>${esc(c.case_no)}</b><div class="small muted">${esc(c.title)}</div></td>
                    <td><span class="tag plain">${esc(c.case_type)}</span></td>
                    <td class="small muted2">${esc(c.court || '—')}</td>
                    <td class="small muted">${fmtDate(c.judged_at)}</td>
                    <td class="small">${c.char_count}</td>
                    <td><span class="tag ${t[0]}">${t[1]}</span></td>
                    <td class="nowrap">
                      <button class="btn btn-secondary btn-sm cs-view" data-id="${c.case_id}">查看/编辑</button>
                      ${c.status === 'PENDING' ? `<button class="btn btn-primary btn-sm cs-cfm" data-id="${c.case_id}">确认入库</button>` : ''}
                      ${c.task_ref_cnt === 0 && (c.std_ref_cnt || 0) === 0 ? `<button class="btn btn-danger btn-sm cs-del" data-id="${c.case_id}">删除</button>` : ''}
                    </td>
                  </tr>`;
                }).join('')}
              </tbody>
            </table>
          </div>
        ` : renderEmpty('暂无文书', '点击右上角上传 PDF/DOCX/TXT 或粘贴裁判文书')}
      </div>
    `;

    const doSearch = () => {
      q = ctx.body.querySelector('#cs-q').value;
      status = ctx.body.querySelector('#cs-st').value;
      load();
    };
    ctx.body.querySelector('#cs-search').onclick = doSearch;
    ctx.body.querySelector('#cs-q').onkeydown = (e) => { if (e.key === 'Enter') doSearch(); };
    const cfmAll = ctx.body.querySelector('#cs-confirm-all');
    if (cfmAll) cfmAll.onclick = async () => {
      const r = await api.post('/api/cases/confirm', { case_ids: pendingIds });
      toast(`已确认入库 ${r.confirmed} 份文书`, 'success');
      load();
    };
    ctx.body.querySelectorAll('.cs-cfm').forEach((b) => {
      b.onclick = async () => {
        await api.post('/api/cases/confirm', { case_ids: [Number(b.dataset.id)] });
        toast('已确认入库并锁定裁判理由', 'success');
        load();
      };
    });
    ctx.body.querySelectorAll('.cs-del').forEach((b) => {
      b.onclick = async () => {
        if (!(await confirmModal({ title: '删除文书', message: '确认永久删除该文书吗？', danger: true }))) return;
        try { await api.delete(`/api/cases/${b.dataset.id}`); toast('已删除', 'info'); load(); } catch (e) { toast(e.message, 'danger'); }
      };
    });
    ctx.body.querySelectorAll('.cs-view').forEach((b) => {
      b.onclick = async () => {
        const c = await api.get(`/api/cases/${b.dataset.id}`);
        const locked = c.status !== 'PENDING';
        openModal({
          title: `文书详情 · ${c.case_no}`,
          size: 'lg',
          bodyHtml: `
            <div class="field-row">
              <div class="field"><label>案号</label><input class="inp" id="ce-no" value="${esc(c.case_no)}" /></div>
              <div class="field"><label>标题</label><input class="inp" id="ce-ti" value="${esc(c.title)}" /></div>
            </div>
            <div class="field-row-3">
              <div class="field"><label>案由</label><input class="inp" id="ce-tp" value="${esc(c.case_type)}" /></div>
              <div class="field"><label>法院</label><input class="inp" id="ce-ct" value="${esc(c.court)}" /></div>
              <div class="field"><label>裁判日期</label><input class="inp" type="date" id="ce-dt" value="${esc(fmtDate(c.judged_at) === '—' ? '' : fmtDate(c.judged_at))}" /></div>
            </div>
            <div class="field-row">
              <div class="field"><label>裁判理由起始偏移 ${locked ? '(已锁定)' : ''}</label><input class="inp" type="number" id="ce-rs" value="${c.reasoning_start}" ${locked ? 'disabled' : ''} /></div>
              <div class="field"><label>裁判理由结束偏移（全文共 ${Array.from(c.full_text).length} 字）</label><input class="inp" type="number" id="ce-re" value="${c.reasoning_end}" ${locked ? 'disabled' : ''} /></div>
            </div>
            <div class="field"><label>当前提取的裁判理由（只读预览）</label><textarea class="inp" rows="8" readonly>${esc(c.reasoning_text)}</textarea></div>
          `,
          footHtml: `<button class="btn btn-secondary" id="ce-no-btn">关闭</button><button class="btn btn-primary" id="ce-save">保存修改</button>`,
          onMount: (m) => {
            m.querySelector('#ce-no-btn').onclick = closeModal;
            m.querySelector('#ce-save').onclick = async () => {
              const payload = {
                case_no: m.querySelector('#ce-no').value,
                title: m.querySelector('#ce-ti').value,
                case_type: m.querySelector('#ce-tp').value,
                court: m.querySelector('#ce-ct').value,
                judged_at: m.querySelector('#ce-dt').value || null,
              };
              if (!locked) {
                payload.reasoning_start = Number(m.querySelector('#ce-rs').value);
                payload.reasoning_end = Number(m.querySelector('#ce-re').value);
              }
              try {
                await api.patch(`/api/cases/${c.case_id}`, payload);
                toast('文书信息已更新', 'success');
                closeModal();
                load();
              } catch (e) { toast(e.message, 'danger'); }
            };
          },
        });
      };
    });
  };

  document.getElementById('cs-paste').onclick = () => {
    openModal({
      title: '粘贴新建裁判文书',
      size: 'lg',
      bodyHtml: `
        <div class="field-row">
          <div class="field"><label>案号（留空自动识别）</label><input class="inp" id="cp-no" placeholder="如（2024）民终 501 号" /></div>
          <div class="field"><label>标题（留空自动识别）</label><input class="inp" id="cp-ti" placeholder="如 侵害商业秘密纠纷" /></div>
        </div>
        <div class="field"><label>文书正文（系统自动定位「本院认为」裁判理由段）</label><textarea class="inp" id="cp-txt" rows="10" placeholder="粘贴完整裁判文书或裁判理由正文…"></textarea></div>
        <label class="small center"><input type="checkbox" id="cp-cfm" checked /> 直接确认入库（可立即分配任务）</label>
      `,
      footHtml: `<button class="btn btn-secondary" id="cp-cancel">取消</button><button class="btn btn-primary" id="cp-ok">创建文书</button>`,
      onMount: (m) => {
        m.querySelector('#cp-cancel').onclick = closeModal;
        m.querySelector('#cp-ok').onclick = async () => {
          try {
            await api.post('/api/cases/paste', {
              case_no: m.querySelector('#cp-no').value,
              title: m.querySelector('#cp-ti').value,
              full_text: m.querySelector('#cp-txt').value,
              confirm: m.querySelector('#cp-cfm').checked,
            });
            toast('文书创建成功', 'success');
            closeModal();
            load();
          } catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };

  document.getElementById('cs-upload').onclick = () => {
    openModal({
      title: '批量上传裁判文书（1～100 份）',
      bodyHtml: `
        <input type="file" id="cu-files" multiple accept=".pdf,.docx,.txt" class="inp" />
        <div class="small muted">支持 PDF（文本型，扫描件将自动跳过提示）、DOCX、TXT（自动探测编码）。</div>
        <div id="cu-res"></div>
      `,
      footHtml: `<button class="btn btn-secondary" id="cu-close">关闭</button><button class="btn btn-primary" id="cu-go">开始上传解析</button>`,
      onMount: (m) => {
        m.querySelector('#cu-close').onclick = () => { closeModal(); load(); };
        m.querySelector('#cu-go').onclick = async () => {
          const fl = m.querySelector('#cu-files').files;
          if (!fl.length) return toast('请先选择文件', 'warning');
          const fd = new FormData();
          for (const f of fl) fd.append('files', f);
          try {
            const r = await api.post('/api/cases/import', fd);
            m.querySelector('#cu-res').innerHTML = `
              <div class="notice success small">成功导入 ${r.imported.length} 份（批次 ${esc(r.batch_no)}），跳过 ${r.skipped.length} 份。</div>
              ${r.skipped.map((s) => `<div class="small danger" style="color:var(--danger);">· ${esc(s.file)}：${esc(s.reason)}</div>`).join('')}
            `;
            load();
          } catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };

  load();
}
