/**
 * 系统管理（人员/班级/审计日志/系统配置/备份）与通知中心/反馈留言。
 */
import { api } from '../api.js';
import { store } from '../store.js';
import { apiUrl, closeModal, esc, fmtBytes, fmtTime, openDemoMailboxModal, openModal, renderEmpty, toast } from '../ui.js';

export async function renderNotifications(ctx) {
  ctx.setHeader('通知与反馈中心', '站内事件通知与师生反馈/提问记录', '<button class="btn btn-secondary btn-sm" id="nf-all">全部标为已读</button>');
  const canReply = (store.user.roles || []).some((r) => ['ADMIN', 'TEACHER', 'JUDGE'].includes(r));
  const [nRes, fRes] = await Promise.all([api.get('/api/notifications'), api.get('/api/feedback')]);
  store.setUnread(nRes.unread_count || 0);

  ctx.body.innerHTML = `
    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h2>站内通知（未读 ${nRes.unread_count}）</h2></div>
        <div class="col" style="gap:8px;">
          ${(nRes.items || []).length ? nRes.items.map((n) => `
            <div class="notif-row ${n.is_read ? '' : 'unread'}" data-nid="${n.n_id}" data-link="${esc(n.link)}">
              <span class="udot"></span>
              <div class="grow">
                <div class="between"><b class="small">${esc(n.title)}</b><span class="muted" style="font-size:11px;">${fmtTime(n.created_at)}</span></div>
                <div class="small muted2" style="margin-top:2px;">${esc(n.content)}</div>
              </div>
            </div>
          `).join('') : renderEmpty('暂无通知')}
        </div>
      </div>
      <div class="card">
        <div class="card-head"><h2>反馈与提问箱（${(fRes.items || []).length}）</h2></div>
        <div class="col" style="gap:8px;">
          ${(fRes.items || []).length ? fRes.items.map((f) => `
            <div class="pop">
              <div class="h">
                <span class="tag plain">${esc(f.msg_type)}</span>
                <b>${esc(f.sender_name)}</b>
                <span class="tag ${f.status === 'REPLIED' ? 'success' : 'warning'}">${f.status === 'REPLIED' ? '已回复' : '待回复'}</span>
                <div class="right"><span class="muted small">${fmtTime(f.created_at)}</span></div>
              </div>
              <div class="def">${esc(f.content)}</div>
              ${f.reply ? `<div class="notice success small"><b>回复：</b>${esc(f.reply)}</div>` : (canReply ? `<button class="btn btn-secondary btn-sm fb-reply" data-id="${f.msg_id}" style="align-self:flex-end;">回复</button>` : '')}
            </div>
          `).join('') : renderEmpty('暂无反馈留言')}
        </div>
      </div>
    </div>
  `;

  document.getElementById('nf-all').onclick = async () => {
    await api.post('/api/notifications/read-all', {});
    store.setUnread(0);
    toast('已全部标为已读', 'success');
    ctx.reload();
  };
  ctx.body.querySelectorAll('.notif-row').forEach((el) => {
    el.onclick = async () => {
      await api.post(`/api/notifications/${el.dataset.nid}/read`, {});
      if (el.dataset.link) location.hash = el.dataset.link;
    };
  });
  ctx.body.querySelectorAll('.fb-reply').forEach((b) => {
    b.onclick = () => {
      openModal({
        title: '回复反馈 / 提问',
        bodyHtml: `<textarea class="inp" id="fr-txt" rows="4"></textarea>`,
        footHtml: `<button class="btn btn-secondary" id="fr-no">取消</button><button class="btn btn-primary" id="fr-ok">发送回复</button>`,
        onMount: (m) => {
          m.querySelector('#fr-no').onclick = closeModal;
          m.querySelector('#fr-ok').onclick = async () => {
            try { await api.post(`/api/feedback/${b.dataset.id}/reply`, { reply: m.querySelector('#fr-txt').value }); toast('回复已发送', 'success'); closeModal(); ctx.reload(); }
            catch (e) { toast(e.message, 'danger'); }
          };
        },
      });
    };
  });
}

export async function renderAdmin(ctx) {
  const isAdmin = (store.user.roles || []).includes('ADMIN');
  let tab = 'users';

  const paint = async () => {
    ctx.setHeader(
      '系统与组织管理',
      '用户账号、教学班、算法参数、只读审计日志与手动备份',
      `
        <div class="seg">
          <button class="${tab === 'users' ? 'on' : ''}" id="ad-t-u">人员</button>
          <button class="${tab === 'classes' ? 'on' : ''}" id="ad-t-c">教学班</button>
          ${isAdmin ? `<button class="${tab === 'ops' ? 'on' : ''}" id="ad-t-o">审计与运维</button>` : ''}
        </div>
      `
    );
    document.getElementById('ad-t-u').onclick = () => { tab = 'users'; paint(); };
    document.getElementById('ad-t-c').onclick = () => { tab = 'classes'; paint(); };
    const to = document.getElementById('ad-t-o');
    if (to) to.onclick = () => { tab = 'ops'; paint(); };

    if (tab === 'users') {
      const uRes = await api.get('/api/users?page_size=200');
      const users = uRes.items || [];
      ctx.body.innerHTML = `
        <div class="card">
          <div class="card-head">
            <h2>用户列表（${users.length}）</h2>
            ${isAdmin ? `
              <div class="right">
                <a class="btn btn-secondary btn-sm" href="${apiUrl('/api/users/import-template')}">下载导入模板</a>
                <button class="btn btn-secondary btn-sm" id="u-imp">批量导入</button>
                <button class="btn btn-primary btn-sm" id="u-new">新建用户</button>
              </div>
            ` : ''}
          </div>
          <div class="tbl-wrap"><table class="data">
            <thead><tr><th>学工号</th><th>姓名</th><th>邮箱</th><th>角色</th><th>状态</th>${isAdmin ? '<th>操作</th>' : ''}</tr></thead>
            <tbody>
              ${users.map((u) => `<tr>
                <td class="mono">${esc(u.user_no)}</td>
                <td><b>${esc(u.name)}</b></td>
                <td class="small muted2">${esc(u.email)}</td>
                <td><div class="wrap">${(u.roles || []).map((r) => `<span class="tag plain">${esc(r)}</span>`).join('')}</div></td>
                <td><span class="tag ${u.status === 'ACTIVE' ? 'success' : 'danger'}">${u.status === 'ACTIVE' ? '启用' : '停用'}</span></td>
                ${isAdmin ? `<td class="nowrap">
                  <button class="btn btn-secondary btn-sm u-edit" data-id="${u.user_id}">改角色</button>
                  <button class="btn btn-secondary btn-sm u-toggle" data-id="${u.user_id}" data-st="${u.status}">${u.status === 'ACTIVE' ? '停用' : '启用'}</button>
                  <button class="btn btn-secondary btn-sm u-rst" data-id="${u.user_id}">重置密码</button>
                </td>` : ''}
              </tr>`).join('')}
            </tbody>
          </table></div>
        </div>
      `;
      if (isAdmin) {
        ctx.body.querySelectorAll('.u-edit').forEach((b) => {
          b.onclick = () => {
            const u = users.find((x) => x.user_id === Number(b.dataset.id));
            openModal({
              title: `编辑角色 · ${u.name}`,
              bodyHtml: `<div class="wrap">${['ADMIN', 'TEACHER', 'JUDGE', 'ANNOTATOR', 'STUDENT'].map((r) => `<label class="small center" style="margin-right:10px;"><input type="checkbox" class="eu-role" value="${r}" ${(u.roles || []).includes(r) ? 'checked' : ''} /> ${r}</label>`).join('')}</div>`,
              footHtml: '<button class="btn btn-secondary" id="eu-c">取消</button><button class="btn btn-primary" id="eu-ok">保存</button>',
              onMount: (m) => {
                m.querySelector('#eu-c').onclick = closeModal;
                m.querySelector('#eu-ok').onclick = async () => {
                  const roles = [...m.querySelectorAll('.eu-role:checked')].map((x) => x.value);
                  try { await api.patch(`/api/users/${u.user_id}`, { roles }); toast('角色已更新', 'success'); closeModal(); paint(); }
                  catch (e) { toast(e.message, 'danger'); }
                };
              },
            });
          };
        });
        ctx.body.querySelectorAll('.u-toggle').forEach((b) => {
          b.onclick = async () => {
            try {
              const r = await api.patch(`/api/users/${b.dataset.id}`, { status: b.dataset.st === 'ACTIVE' ? 'DISABLED' : 'ACTIVE' });
              toast(r.warning || '状态已更新', r.warning ? 'warning' : 'success', 4500);
              paint();
            } catch (e) { toast(e.message, 'danger'); }
          };
        });
        ctx.body.querySelectorAll('.u-rst').forEach((b) => {
          b.onclick = async () => {
            try {
              const r = await api.post(`/api/users/${b.dataset.id}/reset-password`, {});
              toast(`已重置密码，临时密码：${r.temp_password}`, 'success', 8000);
            } catch (e) { toast(e.message, 'danger'); }
          };
        });
        ctx.body.querySelector('#u-new').onclick = () => {
          openModal({
            title: '新建用户',
            bodyHtml: `
              <div class="field-row">
                <div class="field"><label>学工号</label><input class="inp" id="nu-no" /></div>
                <div class="field"><label>姓名</label><input class="inp" id="nu-name" /></div>
              </div>
              <div class="field"><label>邮箱</label><input class="inp" id="nu-email" type="email" /></div>
              <div class="field"><label>角色</label>
                <div class="wrap">${['ADMIN', 'TEACHER', 'JUDGE', 'ANNOTATOR', 'STUDENT'].map((r) => `<label class="small center" style="margin-right:8px;"><input type="checkbox" class="nu-role" value="${r}" ${r === 'STUDENT' ? 'checked' : ''} /> ${r}</label>`).join('')}</div>
              </div>
            `,
            footHtml: `<button class="btn btn-secondary" id="nu-c">取消</button><button class="btn btn-primary" id="nu-ok">创建</button>`,
            onMount: (m) => {
              m.querySelector('#nu-c').onclick = closeModal;
              m.querySelector('#nu-ok').onclick = async () => {
                const roles = [...m.querySelectorAll('.nu-role:checked')].map((x) => x.value);
                try {
                  const r = await api.post('/api/users', { user_no: m.querySelector('#nu-no').value, name: m.querySelector('#nu-name').value, email: m.querySelector('#nu-email').value, roles });
                  toast(`创建成功，临时密码：${r.temp_password}`, 'success', 8000);
                  closeModal(); paint();
                } catch (e) { toast(e.message, 'danger'); }
              };
            },
          });
        };
        ctx.body.querySelector('#u-imp').onclick = () => {
          openModal({
            title: 'Excel 批量导入用户',
            bodyHtml: `<input type="file" id="ui-f" accept=".xlsx" class="inp" /><div id="ui-out"></div>`,
            footHtml: `<button class="btn btn-secondary" id="ui-c">关闭</button><button class="btn btn-primary" id="ui-ok">导入</button>`,
            onMount: (m) => {
              m.querySelector('#ui-c').onclick = () => { closeModal(); paint(); };
              m.querySelector('#ui-ok').onclick = async () => {
                const f = m.querySelector('#ui-f').files[0];
                if (!f) return;
                const fd = new FormData(); fd.append('file', f);
                const r = await api.post('/api/users/import', fd);
                m.querySelector('#ui-out').innerHTML = `<div class="notice success small">成功 ${r.created.length} 人，失败 ${r.failed.length} 人。</div>${r.failed.map((x) => `<div class="small" style="color:var(--danger);">第 ${x.row} 行：${esc(x.reason)}</div>`).join('')}`;
              };
            },
          });
        };
      }
    } else if (tab === 'classes') {
      const cRes = await api.get('/api/classes');
      const classes = cRes.items || [];
      ctx.body.innerHTML = `
        <div class="card">
          <div class="card-head">
            <h2>教学班列表（${classes.length}）</h2>
            <button class="btn btn-primary btn-sm" id="cl-new">新建教学班</button>
          </div>
          <div class="tbl-wrap"><table class="data">
            <thead><tr><th>名称</th><th>学期</th><th>授课教师</th><th>邀请码</th><th>人数</th><th>操作</th></tr></thead>
            <tbody>
              ${classes.map((c) => `<tr>
                <td><b>${esc(c.name)}</b></td>
                <td class="small">${esc(c.term)}</td>
                <td class="small">${esc(c.teacher_name)}</td>
                <td><span class="tag info mono">${esc(c.invite_code)}</span></td>
                <td>${c.member_cnt}</td>
                <td><button class="btn btn-secondary btn-sm cl-mem" data-id="${c.class_id}" data-name="${esc(c.name)}">成员</button></td>
              </tr>`).join('')}
            </tbody>
          </table></div>
        </div>
      `;
      ctx.body.querySelector('#cl-new').onclick = () => {
        openModal({
          title: '新建教学班',
          bodyHtml: `<div class="field"><label>名称</label><input class="inp" id="nc-n" placeholder="如 2026秋 法学2班" /></div><div class="field"><label>学期</label><input class="inp" id="nc-t" value="2026-2027-1" /></div>`,
          footHtml: `<button class="btn btn-secondary" id="nc-c">取消</button><button class="btn btn-primary" id="nc-ok">创建</button>`,
          onMount: (m) => {
            m.querySelector('#nc-c').onclick = closeModal;
            m.querySelector('#nc-ok').onclick = async () => {
              try { await api.post('/api/classes', { name: m.querySelector('#nc-n').value, term: m.querySelector('#nc-t').value }); toast('教学班已创建', 'success'); closeModal(); paint(); }
              catch (e) { toast(e.message, 'danger'); }
            };
          },
        });
      };
      ctx.body.querySelectorAll('.cl-mem').forEach((b) => {
        b.onclick = async () => {
          const cid = b.dataset.id;
          const [r, uRes] = await Promise.all([api.get(`/api/classes/${cid}/members`), api.get('/api/users?status=ACTIVE&page_size=200')]);
          const memIds = new Set((r.items || []).map((x) => x.user_id));
          const cands = (uRes.items || []).filter((u) => !memIds.has(u.user_id));
          openModal({
            title: `班级成员 · ${b.dataset.name}`,
            size: 'lg',
            bodyHtml: `
              ${cands.length ? `
                <div class="row" style="gap:8px;">
                  <select class="inp" id="cm-add-u">${cands.map((u) => `<option value="${u.user_id}">${esc(u.name)} (${esc(u.user_no)})</option>`).join('')}</select>
                  <button class="btn btn-primary btn-sm nowrap" id="cm-add-btn">添加成员</button>
                </div>
              ` : ''}
              <table class="data"><thead><tr><th>学号</th><th>姓名</th><th>邮箱</th><th></th></tr></thead><tbody>${(r.items || []).map((u) => `<tr><td class="mono">${esc(u.user_no)}</td><td>${esc(u.name)}</td><td class="small muted2">${esc(u.email)}</td><td><button class="btn-ghost btn-sm cm-rm" data-uid="${u.user_id}" style="color:var(--danger);">移出</button></td></tr>`).join('')}</tbody></table>
            `,
            footHtml: `<button class="btn btn-primary" id="cm-c">关闭</button>`,
            onMount: (m) => {
              m.querySelector('#cm-c').onclick = () => { closeModal(); paint(); };
              const ab = m.querySelector('#cm-add-btn');
              if (ab) ab.onclick = async () => {
                await api.post(`/api/classes/${cid}/members`, { user_id: Number(m.querySelector('#cm-add-u').value) });
                toast('已添加成员', 'success'); closeModal(); b.click();
              };
              m.querySelectorAll('.cm-rm').forEach((rb) => {
                rb.onclick = async () => {
                  await api.delete(`/api/classes/${cid}/members/${rb.dataset.uid}`);
                  toast('已移出', 'info'); closeModal(); b.click();
                };
              });
            },
          });
        };
      });
    } else {
      const [cfg, logs, bks] = await Promise.all([
        api.get('/api/admin/config'),
        api.get('/api/admin/audit-logs?limit=80'),
        api.get('/api/admin/backups'),
      ]);
      ctx.body.innerHTML = `
        <div class="grid-2">
          <div class="card">
            <div class="card-head"><h2>系统算法参数</h2></div>
            <div class="col" style="gap:8px;">
              ${(cfg.items || []).map((c) => `
                <div class="between" style="gap:10px;">
                  <div class="grow"><b class="mono small">${esc(c.config_key)}</b><div class="small muted">${esc(c.description)}</div></div>
                  <input class="inp cfg-val" data-k="${esc(c.config_key)}" value="${esc(c.config_value)}" style="width:90px;" />
                  <button class="btn btn-secondary btn-sm cfg-save" data-k="${esc(c.config_key)}">保存</button>
                </div>
              `).join('')}
            </div>
          </div>
          <div class="card">
            <div class="card-head">
              <h2>数据库与文件备份</h2>
              <div class="right">
                ${window.__APP_CONFIG__?.showDemoHint ? '<button class="btn btn-secondary btn-sm" id="bk-mail">模拟邮件箱</button>' : ''}
                <button class="btn btn-primary btn-sm" id="bk-run">立即手动备份</button>
              </div>
            </div>
            <div class="tbl-wrap"><table class="data">
              <thead><tr><th>方式</th><th>状态</th><th>大小</th><th>时间</th></tr></thead>
              <tbody>
                ${(bks.items || []).length ? bks.items.map((b) => `<tr><td>${esc(b.trigger_type)}</td><td><span class="tag ${b.status === 'DONE' ? 'success' : 'danger'}">${esc(b.status)}</span></td><td class="small">${fmtBytes(b.size_bytes)}</td><td class="small muted">${fmtTime(b.created_at)}</td></tr>`).join('') : `<tr><td colspan="4">${renderEmpty('暂无备份记录')}</td></tr>`}
              </tbody>
            </table></div>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h2>只读审计日志（数据库触发器防篡改）</h2></div>
          <div class="tbl-wrap" style="max-height:360px;"><table class="data">
            <thead><tr><th>时间</th><th>操作人</th><th>角色</th><th>动作</th><th>目标</th><th>详情</th></tr></thead>
            <tbody>
              ${(logs.items || []).map((l) => `<tr>
                <td class="small muted nowrap">${fmtTime(l.created_at)}</td>
                <td class="small">${esc(l.user_name || l.user_no || '系统')}</td>
                <td><span class="tag plain">${esc(l.role_code || '—')}</span></td>
                <td class="mono small">${esc(l.action)}</td>
                <td class="mono small">${esc(l.target_type)}:${esc(l.target_id)}</td>
                <td class="mono small muted2">${esc(JSON.stringify(l.detail || {}))}</td>
              </tr>`).join('')}
            </tbody>
          </table></div>
        </div>
      `;
      ctx.body.querySelectorAll('.cfg-save').forEach((b) => {
        b.onclick = async () => {
          const val = ctx.body.querySelector(`.cfg-val[data-k="${b.dataset.k}"]`).value;
          await api.patch(`/api/admin/config/${encodeURIComponent(b.dataset.k)}`, { value: val });
          toast('参数已更新', 'success');
        };
      });
      const bm = ctx.body.querySelector('#bk-mail');
      if (bm) bm.onclick = openDemoMailboxModal;
      ctx.body.querySelector('#bk-run').onclick = async (e) => {
        e.target.disabled = true;
        e.target.textContent = '备份中…';
        try {
          const r = await api.post('/api/admin/backups', {});
          toast(r.status === 'DONE' ? `备份成功（${fmtBytes(r.size_bytes)}）` : `备份失败：${r.error_msg}`, r.status === 'DONE' ? 'success' : 'danger', 5000);
          paint();
        } catch (err) { toast(err.message, 'danger'); paint(); }
      };
    }
  };
  paint();
}
