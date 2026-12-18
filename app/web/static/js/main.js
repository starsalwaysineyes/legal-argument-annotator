/**
 * 前端 SPA 入口：会话引导、强制改密弹窗、30 分钟空闲自动登出（提前 30s 刷新离线队列）、
 * 角色筛选侧边栏、多角色切换器、Hash 路由分发。
 */
import { api, flushOfflineQueue, setApiHandlers, setCsrfToken } from './api.js';
import { ROLE_LABELS, store } from './store.js';
import { closeDrawer, closeModal, esc, openDemoMailboxModal, openManualModal, openModal, toast } from './ui.js';
import { renderAdjudicate, renderExperts, renderJudgeQueue } from './views/adjudicate.js';
import { renderAdmin, renderNotifications } from './views/admin.js';
import { renderAnnotateProp, renderAnnotateRel } from './views/annotate.js';
import { renderCases } from './views/cases.js';
import { renderDashboard } from './views/dashboard.js';
import { renderExports } from './views/exports.js';
import { renderGuides } from './views/guides.js';
import { DEMO_ACCOUNTS, renderLogin } from './views/login.js';
import { renderAttempt, renderEvaluation, renderMastery, renderPracticeHub } from './views/practice.js';
import { renderStats } from './views/stats.js';
import { renderTaskDetail, renderTasks } from './views/tasks.js';
import { renderSampleEditor, renderTeaching } from './views/teaching.js';

const appEl = document.getElementById('app');
let currentCleanup = null;
let idleFlushTimer = null;
let idleLogoutTimer = null;
let notifPollTimer = null;

function clearTimers() {
  clearTimeout(idleFlushTimer);
  clearTimeout(idleLogoutTimer);
  clearInterval(notifPollTimer);
}

function resetIdleTimer() {
  if (!store.user) return;
  const ttlMin = (window.__APP_CONFIG__ && window.__APP_CONFIG__.sessionTtlMinutes) || 30;
  const ttlMs = Math.max(5, ttlMin) * 60 * 1000;
  clearTimeout(idleFlushTimer);
  clearTimeout(idleLogoutTimer);
  idleFlushTimer = setTimeout(() => { flushOfflineQueue(); }, ttlMs - 30000);
  idleLogoutTimer = setTimeout(async () => {
    await flushOfflineQueue();
    try { await api.post('/api/auth/logout', {}); } catch (_) {}
    store.setUser(null);
    toast('由于长时间未操作，已为您安全退出登录。', 'warning', 5000);
    showLogin();
  }, ttlMs);
}
['click', 'keydown', 'mousemove'].forEach((ev) => window.addEventListener(ev, resetIdleTimer, { passive: true }));

function showChangePasswordModal(forced = false) {
  openModal({
    title: forced ? '首次登录 · 请修改初始密码' : '修改登录密码',
    closable: !forced,
    bodyHtml: `
      ${forced ? '<div class="notice warning small">根据安全策略，您需先修改初始密码后方可继续使用系统。</div>' : ''}
      <div class="field"><label>当前密码</label><input class="inp" type="password" id="cp-old" /></div>
      <div class="field"><label>新密码（至少 8 位，含字母和数字）</label><input class="inp" type="password" id="cp-new" /></div>
      <div class="field"><label>确认新密码</label><input class="inp" type="password" id="cp-new2" /></div>
    `,
    footHtml: `
      ${forced ? '' : '<button class="btn btn-secondary" id="cp-no">取消</button>'}
      <button class="btn btn-primary" id="cp-ok">确认修改</button>
    `,
    onMount: (m) => {
      const no = m.querySelector('#cp-no');
      if (no) no.onclick = closeModal;
      m.querySelector('#cp-ok').onclick = async () => {
        const n1 = m.querySelector('#cp-new').value;
        const n2 = m.querySelector('#cp-new2').value;
        if (n1 !== n2) return toast('两次输入的新密码不一致', 'warning');
        try {
          await api.post('/api/auth/change-password', { old_password: m.querySelector('#cp-old').value, new_password: n1 });
          toast('密码修改成功', 'success');
          if (store.user) store.user.must_change_pwd = false;
          closeModal();
        } catch (e) { toast(e.message, 'danger'); }
      };
    },
  });
}

function showJoinClassModal() {
  openModal({
    title: '通过邀请码加入教学班',
    bodyHtml: `<div class="field"><label>8 位邀请码（如 LAW2026A）</label><input class="inp mono" id="jc-code" placeholder="输入邀请码" /></div>`,
    footHtml: `<button class="btn btn-secondary" id="jc-no">取消</button><button class="btn btn-primary" id="jc-ok">加入</button>`,
    onMount: (m) => {
      m.querySelector('#jc-no').onclick = closeModal;
      m.querySelector('#jc-ok').onclick = async () => {
        try {
          const r = await api.post('/api/classes/join', { invite_code: m.querySelector('#jc-code').value });
          toast(`已加入教学班：${r.name}`, 'success');
          closeModal();
        } catch (e) { toast(e.message, 'danger'); }
      };
    },
  });
}

function navConfig(role, allRoles) {
  const has = (r) => allRoles.includes(r);
  const groups = [
    {
      label: '总览',
      items: [
        { hash: '#dashboard', text: '工作台首页' },
        { hash: '#notifications', text: '通知与反馈', badge: 'unread' },
      ],
    },
    {
      label: '科研标注',
      items: [
        { hash: '#tasks', text: '标注任务' },
        ...(has('JUDGE') || has('TEACHER') || has('ADMIN') ? [
          { hash: '#judge-queue', text: '裁定队列' },
          { hash: '#experts', text: '待专家裁决' },
        ] : []),
        ...(has('TEACHER') || has('ADMIN') ? [
          { hash: '#cases', text: '裁判文书库' },
          { hash: '#exports', text: '成果导出' },
        ] : []),
        { hash: '#guides', text: '标注指南' },
      ],
    },
    {
      label: '教学支持',
      items: [
        { hash: '#practice', text: '练习与自查' },
        { hash: '#mastery', text: '个人掌握度' },
        ...(has('TEACHER') || has('ADMIN') ? [
          { hash: '#teaching', text: '样例与知识点' },
          { hash: '#stats', text: '班级学情' },
        ] : []),
      ],
    },
  ];
  if (has('ADMIN') || has('TEACHER')) {
    groups.push({ label: '系统', items: [{ hash: '#admin', text: '组织与运维' }] });
  }
  return groups;
}

function renderShell() {
  const u = store.user;
  const groups = navConfig(u.active_role, u.roles || []);
  appEl.innerHTML = `
    <aside class="sidebar">
      <div class="logo">
        <div class="mark">法</div>
        <div class="txt"><b>法律论证标注</b><span>v1.1 · 科研与教学</span></div>
      </div>
      ${groups.map((g) => `
        <div class="nav-group">${esc(g.label)}</div>
        ${g.items.map((it) => `
          <a class="nav-item" href="${it.hash}" data-hash="${it.hash}">
            <span class="dot"></span>
            <span>${esc(it.text)}</span>
            ${it.badge === 'unread' ? `<span class="badge" id="sb-unread" style="display:${store.unreadCount ? 'inline' : 'none'};">${store.unreadCount}</span>` : ''}
          </a>
        `).join('')}
      `).join('')}
      <div class="spacer"></div>
      <div class="role-box" style="flex-direction:column;align-items:stretch;">
        <div class="center">
          <span class="avatar">${esc(u.name[0])}</span>
          <div class="txt">
            <b>${esc(u.name)}</b>
            <span>${esc(u.user_no)}</span>
          </div>
        </div>
        ${(u.roles || []).length > 1 ? `
          <select class="role-switcher" id="sb-role">
            ${u.roles.map((r) => `<option value="${r}" ${r === u.active_role ? 'selected' : ''}>当前身份：${esc(ROLE_LABELS[r] || r)}</option>`).join('')}
          </select>
        ` : `<div class="small" style="color:var(--sidebar-text);margin-top:4px;">身份：${esc(ROLE_LABELS[u.active_role] || u.active_role)}</div>`}
        <div class="sidebar-actions">
          <button id="sb-join">加班</button>
          <button id="sb-pwd">改密</button>
          <button id="sb-logout">退出</button>
        </div>
      </div>
    </aside>
    <div class="main" id="main-wrap">
      <div class="practice-banner" id="practice-banner" style="display:none;">
        <div><span class="pill">练习模式</span>当前为教学练习视图，作答数据与正式科研定稿严格隔离</div>
        <a href="#practice" style="color:#fff;text-decoration:underline;font-size:12px;">返回练习中心</a>
      </div>
      <header class="topbar">
        <div class="titles">
          <h1 id="tb-title">加载中…</h1>
          <p id="tb-sub"></p>
        </div>
        <div class="actions">
          <span class="sync-pill" id="tb-sync"><span class="sdot"></span><span id="tb-sync-txt">已就绪</span></span>
          ${window.__APP_CONFIG__?.showDemoHint ? '<button class="demo-pill" id="tb-demo-sw" title="答辩/演示一键切换测试账号">演示切号</button><button class="btn btn-ghost btn-sm" id="tb-mailbox" title="查看本地模拟邮件箱">邮件箱</button>' : ''}
          <button class="btn btn-ghost btn-sm" id="tb-manual">手册</button>
          <div class="center" id="tb-actions"></div>
        </div>
      </header>
      <main class="content" id="page-body"></main>
    </div>
  `;

  document.getElementById('tb-manual').onclick = openManualModal;
  const mbBtn = document.getElementById('tb-mailbox');
  if (mbBtn) mbBtn.onclick = openDemoMailboxModal;
  const dsw = document.getElementById('tb-demo-sw');
  if (dsw) {
    dsw.onclick = () => {
      openModal({
        title: '演示模式 · 一键切换体验账号',
        bodyHtml: `
          <div class="small muted2">当前：<b>${esc(store.user.name)}</b>（${esc(store.user.user_no)}）。点击下方任意账号立即签发真实会话，无需退出重登。</div>
          <div class="col" style="gap:8px;">
            ${DEMO_ACCOUNTS.map((d, i) => `
              <button type="button" class="cand dsw-pick ${d.acc === store.user.user_no ? 'picked' : ''}" data-idx="${i}" style="width:100%;cursor:pointer;justify-content:space-between;align-items:center;">
                <div class="center"><span class="avatar">${esc(d.name[0])}</span><div><b>${esc(d.name)}</b> <span class="mono small muted">${esc(d.acc)}</span><div class="small muted2">${esc(d.desc)}</div></div></div>
                <span class="tag info">${esc(d.tag)}</span>
              </button>
            `).join('')}
          </div>
        `,
        onMount: (m) => {
          m.querySelectorAll('.dsw-pick').forEach((b) => {
            b.onclick = async () => {
              const d = DEMO_ACCOUNTS[Number(b.dataset.idx)];
              try {
                const r = await api.post('/api/auth/demo-login', { account: d.acc, role: d.role }, { ignoreAuth: true });
                setCsrfToken(r.csrf_token);
                store.setUser(r.user);
                closeModal();
                toast(`已切换至：${r.user.name}（${ROLE_LABELS[r.user.active_role] || r.user.active_role}）`, 'success');
                renderShell();
                location.hash = '#dashboard';
                route();
              } catch (e) { toast(e.message, 'danger'); }
            };
          });
        },
      });
    };
  }
  document.getElementById('sb-join').onclick = showJoinClassModal;
  document.getElementById('sb-pwd').onclick = () => showChangePasswordModal(false);
  document.getElementById('sb-logout').onclick = async () => {
    await flushOfflineQueue();
    try { await api.post('/api/auth/logout', {}); } catch (_) {}
    store.setUser(null);
    clearTimers();
    showLogin();
  };
  const rs = document.getElementById('sb-role');
  if (rs) {
    rs.onchange = async () => {
      try {
        const r = await api.post('/api/auth/switch-role', { role: rs.value });
        store.setUser(r.user);
        toast(`已切换身份为：${ROLE_LABELS[r.user.active_role] || r.user.active_role}`, 'info');
        renderShell();
        route();
      } catch (e) { toast(e.message, 'danger'); }
    };
  }
}

store.subscribe((key) => {
  if (key === 'unread') {
    const b = document.getElementById('sb-unread');
    if (b) {
      b.textContent = String(store.unreadCount);
      b.style.display = store.unreadCount > 0 ? 'inline' : 'none';
    }
  } else if (key === 'sync') {
    const pill = document.getElementById('tb-sync');
    const txt = document.getElementById('tb-sync-txt');
    if (pill && txt) {
      pill.className = `sync-pill ${store.syncState}`;
      txt.textContent = store.syncLabel;
    }
  }
});

async function pollUnread() {
  if (!store.user) return;
  try {
    const r = await api.get('/api/notifications?unread=true');
    store.setUnread(r.unread_count || 0);
  } catch (_) {}
}

function showLogin() {
  if (currentCleanup) { currentCleanup(); currentCleanup = null; }
  clearTimers();
  renderLogin(appEl, (user) => {
    renderShell();
    resetIdleTimer();
    notifPollTimer = setInterval(pollUnread, 30000);
    if (user.must_change_pwd) showChangePasswordModal(true);
    if (!location.hash || location.hash === '#login') location.hash = '#dashboard';
    else route();
  });
}

async function route() {
  if (!store.user) return;
  if (!store.user.must_change_pwd) { closeModal(); closeDrawer(); }
  if (currentCleanup) { currentCleanup(); currentCleanup = null; }
  const hash = (location.hash || '#dashboard').split('?')[0];
  const body = document.getElementById('page-body');
  const wrap = document.getElementById('main-wrap');
  const banner = document.getElementById('practice-banner');
  if (!body) return;

  document.querySelectorAll('.nav-item').forEach((a) => {
    const base = a.dataset.hash;
    const on = hash === base || (base === '#tasks' && hash.startsWith('#task/')) || (base === '#guides' && hash.startsWith('#guides'));
    a.classList.toggle('active', on);
  });

  const ctx = {
    body,
    reload: () => route(),
    setHeader(title, sub = '', actionsHtml = '', opts = {}) {
      document.getElementById('tb-title').textContent = title;
      document.getElementById('tb-sub').textContent = sub;
      document.getElementById('tb-actions').innerHTML = actionsHtml;
      body.classList.toggle('no-pad', !!opts.noPad);
      wrap.classList.toggle('mode-practice', !!opts.practice);
      banner.style.display = opts.practice ? 'flex' : 'none';
    },
  };

  try {
    let m;
    if (hash === '#dashboard' || hash === '#') currentCleanup = await renderDashboard(ctx);
    else if (hash === '#guides' || hash === '#guides-learn') currentCleanup = await renderGuides(ctx);
    else if (hash === '#cases') currentCleanup = await renderCases(ctx);
    else if (hash === '#tasks') currentCleanup = await renderTasks(ctx);
    else if ((m = hash.match(/^#task\/(\d+)$/))) currentCleanup = await renderTaskDetail(ctx, Number(m[1]));
    else if ((m = hash.match(/^#annotate-prop\/(\d+)$/))) currentCleanup = await renderAnnotateProp(ctx, Number(m[1]));
    else if ((m = hash.match(/^#annotate-rel\/(\d+)$/))) currentCleanup = await renderAnnotateRel(ctx, Number(m[1]));
    else if (hash === '#judge-queue') currentCleanup = await renderJudgeQueue(ctx);
    else if ((m = hash.match(/^#adjudicate-prop\/(\d+)$/))) currentCleanup = await renderAdjudicate(ctx, Number(m[1]), 'PROP');
    else if ((m = hash.match(/^#adjudicate-rel\/(\d+)$/))) currentCleanup = await renderAdjudicate(ctx, Number(m[1]), 'REL');
    else if (hash === '#experts') currentCleanup = await renderExperts(ctx);
    else if (hash === '#teaching') currentCleanup = await renderTeaching(ctx);
    else if ((m = hash.match(/^#sample\/(\d+)$/))) currentCleanup = await renderSampleEditor(ctx, Number(m[1]));
    else if (hash === '#practice') currentCleanup = await renderPracticeHub(ctx);
    else if ((m = hash.match(/^#attempt\/(\d+)$/))) currentCleanup = await renderAttempt(ctx, Number(m[1]));
    else if ((m = hash.match(/^#eval\/(\d+)$/))) currentCleanup = await renderEvaluation(ctx, Number(m[1]));
    else if (hash === '#mastery') currentCleanup = await renderMastery(ctx);
    else if (hash === '#stats') currentCleanup = await renderStats(ctx);
    else if (hash === '#exports') currentCleanup = await renderExports(ctx);
    else if (hash === '#notifications') currentCleanup = await renderNotifications(ctx);
    else if (hash === '#admin') currentCleanup = await renderAdmin(ctx);
    else {
      ctx.setHeader('页面未找到', hash);
      body.innerHTML = `<div class="card"><p>未找到页面 <span class="mono">${esc(hash)}</span>。</p><a class="btn btn-primary btn-sm" href="#dashboard" style="align-self:flex-start;">返回首页</a></div>`;
    }
  } catch (err) {
    if (err.status === 401) return;
    body.innerHTML = `<div class="notice danger">加载失败：${esc(err.message || '未知错误')}</div>`;
  }
}

window.addEventListener('hashchange', route);
setApiHandlers({
  unauthorized: () => {
    if (store.user) {
      store.setUser(null);
      toast('登录会话已过期，请重新登录。', 'warning');
      showLogin();
    }
  },
  syncState: (st, lb) => store.setSync(st, lb),
});

async function boot() {
  try {
    const res = await api.get('/api/me', { ignoreAuth: true });
    setCsrfToken(res.csrf_token);
    store.setUser(res.user);
    renderShell();
    resetIdleTimer();
    flushOfflineQueue();
    notifPollTimer = setInterval(pollUnread, 30000);
    if (res.user.must_change_pwd) showChangePasswordModal(true);
    if (!location.hash) location.hash = '#dashboard';
    else route();
  } catch (_) {
    showLogin();
  }
}
setInterval(() => { if (store.user) flushOfflineQueue(); }, 5000);
boot();
