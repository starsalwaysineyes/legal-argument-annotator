/**
 * 成果导出中心：异步 ZIP 打包（JSON / 两表 Excel / SVG / PNG / JPG + 指南原文件 + 匿名原始标注）。
 */
import { api } from '../api.js';
import { apiUrl, esc, fmtBytes, fmtTime, renderEmpty, toast } from '../ui.js';

export async function renderExports(ctx) {
  ctx.setHeader('成果导出中心', '仅导出已完成关系裁定的只读定稿快照，由后台 Worker 异步打包');
  const tRes = await api.get('/api/tasks');
  const tasks = tRes.items || [];
  let timer = null;

  const paintList = async () => {
    const res = await api.get('/api/exports');
    const items = res.items || [];
    const el = ctx.body.querySelector('#ex-list');
    if (!el) return;
    const stTag = { PENDING: ['plain', '排队中'], RUNNING: ['info', '打包中'], DONE: ['success', '已完成'], FAILED: ['danger', '失败'] };
    el.innerHTML = items.length ? `
      <div class="tbl-wrap"><table class="data">
        <thead><tr><th>文件名</th><th>任务</th><th>进度</th><th>大小</th><th>创建时间</th><th>操作</th></tr></thead>
        <tbody>
          ${items.map((x) => {
            const t = stTag[x.status] || ['plain', x.status];
            return `<tr>
              <td class="mono small">${esc(x.file_name)}</td>
              <td>${esc(x.task_name)}</td>
              <td style="min-width:140px;"><span class="tag ${t[0]}">${t[1]} ${x.progress}%</span><div class="bar" style="margin-top:4px;"><i class="${t[0]}" style="width:${x.progress}%"></i></div>${x.error_msg ? `<div class="small" style="color:var(--danger);">${esc(x.error_msg)}</div>` : ''}</td>
              <td class="small muted">${fmtBytes(x.size_bytes)}</td>
              <td class="small muted">${fmtTime(x.created_at)}</td>
              <td>${x.status === 'DONE' ? `<a class="btn btn-primary btn-sm" href="${apiUrl(`/api/exports/${x.ex_id}/download`)}">下载 ZIP</a>` : '—'}</td>
            </tr>`;
          }).join('')}
        </tbody>
      </table></div>
    ` : renderEmpty('暂无导出记录');

    const active = items.some((x) => x.status === 'PENDING' || x.status === 'RUNNING');
    if (active) timer = setTimeout(paintList, 2000);
  };

  ctx.body.innerHTML = `
    <div class="card">
      <div class="card-head"><h2>新建导出任务</h2></div>
      <div class="field-row">
        <div class="field">
          <label>选择标注任务（自动导出其中全部已完成文书）</label>
          <select class="inp" id="ex-task">
            ${tasks.map((t) => `<option value="${t.task_id}">${esc(t.name)}（已完成 ${t.done_cases}/${t.total_cases}）</option>`).join('')}
          </select>
        </div>
        <div class="field">
          <label>导出内容选项</label>
          <div class="wrap" style="padding-top:6px;gap:12px;">
            <label class="small center"><input type="checkbox" id="o-json" checked /> JSON</label>
            <label class="small center"><input type="checkbox" id="o-xlsx" checked /> Excel（两表）</label>
            <label class="small center"><input type="checkbox" id="o-svg" checked /> SVG 论证图</label>
            <label class="small center"><input type="checkbox" id="o-png" /> PNG</label>
            <label class="small center"><input type="checkbox" id="o-jpg" /> JPG</label>
            <label class="small center"><input type="checkbox" id="o-raw" /> 附匿名原始标注</label>
            <label class="small center"><input type="checkbox" id="o-gd" checked /> 附指南原文件</label>
          </div>
        </div>
      </div>
      <div><button class="btn btn-primary" id="ex-go">提交后台打包</button></div>
    </div>
    <div class="card">
      <div class="card-head"><h2>导出历史</h2></div>
      <div id="ex-list"></div>
    </div>
  `;

  ctx.body.querySelector('#ex-go').onclick = async () => {
    try {
      await api.post('/api/exports', {
        task_id: Number(ctx.body.querySelector('#ex-task').value),
        json: ctx.body.querySelector('#o-json').checked,
        excel: ctx.body.querySelector('#o-xlsx').checked,
        svg: ctx.body.querySelector('#o-svg').checked,
        png: ctx.body.querySelector('#o-png').checked,
        jpg: ctx.body.querySelector('#o-jpg').checked,
        include_raw: ctx.body.querySelector('#o-raw').checked,
        include_guide: ctx.body.querySelector('#o-gd').checked,
      });
      toast('导出任务已提交，后台正在打包…', 'success');
      clearTimeout(timer);
      paintList();
    } catch (e) { toast(e.message, 'danger'); }
  };

  paintList();
  return () => clearTimeout(timer);
}
