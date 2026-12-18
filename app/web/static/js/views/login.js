/**
 * 登录页：支持真实账密登录、模拟校内 SSO 入口、Mock 一键免密演示登录（SHOW_DEMO_HINT=true）与密码找回。
 */
import { api, setCsrfToken } from '../api.js';
import { store } from '../store.js';
import { closeModal, esc, openDemoMailboxModal, openModal, toast } from '../ui.js';

export const DEMO_ACCOUNTS = [
  { acc: '2026001', role: 'ANNOTATOR', name: '林同学', tag: '标注员 / 学生', desc: '命题标注、关系标注、练习与自查' },
  { acc: '2026002', role: 'STUDENT', name: '王同学', tag: '对比标注员', desc: '盲标隔离、多轮练习历史与错题' },
  { acc: 'T002', role: 'JUDGE', name: '陈老师', tag: '裁定者', desc: '命题/关系裁定、待专家裁决' },
  { acc: 'T001', role: 'TEACHER', name: '李老师', tag: '教师', desc: '指南、文书、任务、样例、学情、导出' },
  { acc: 'admin', role: 'ADMIN', name: '系统管理员', tag: '管理员', desc: '人员/班级、审计日志、pg_dump 备份' },
];

export function renderLogin(root, onLoggedIn) {
  const showHint = !!(window.__APP_CONFIG__ && window.__APP_CONFIG__.showDemoHint);
  root.innerHTML = `
    <div class="login" style="width:100%;">
      <div class="brand">
        <div class="mark">法</div>
        <h1>法律论证标注与教学支持系统</h1>
        <div class="en">Legal Argument Annotation &amp; Teaching Support System</div>
        <p style="color:#CBD5E1;">面向法学院裁判文书科研标注与课程教学的一体化平台，严格区分科研定稿快照与教学练习数据，支持版本化标签规则、多人盲标裁定与交互式论证图。</p>
        <ul class="col" style="gap:12px;margin-top:8px;">
          <li><b>●</b><span><b>四阶段单向闭环</b>：命题标注 → 命题裁定 → 关系标注 → 关系裁定 → 结构化与矢量图导出。</span></li>
          <li><b>●</b><span><b>规则跟随指南版本</b>：支持 Word / Excel / JSON 导入解析与版本对比，任务绑定后不可漂移。</span></li>
          <li><b>●</b><span><b>UI5 交互式论证图</b>：支持 S/A/J/M/I 五类关系与嵌套反对关系，一键分层自动布局。</span></li>
          <li><b>●</b><span><b>教学闭环与学情</b>：两阶段练习、自动比对归因、最近 10 次掌握度与定向练习推送。</span></li>
        </ul>
        <div class="foot" style="color:#94A3B8;">PostgreSQL 16 · Flask · 零构建原生 ES Module · Docker Compose 一键部署</div>
      </div>
      <div class="form">
        <div>
          <h2>账号登录</h2>
          <p class="muted small" style="margin-top:4px;">请使用学工号或注册邮箱登录；演示环境支持下方一键免密切换角色</p>
        </div>
        ${showHint ? `
          <button type="button" class="sso" id="lg-sso">
            <span class="avatar sm">校</span>
            <span>模拟校内统一身份认证（SSO）快速登录</span>
            <span class="tag warning" style="margin-left:auto;">Mock 演示</span>
          </button>
          <div class="or">或选择演示角色一键进入</div>
          <div class="roles">
            ${DEMO_ACCOUNTS.map((d, i) => `
              <button type="button" class="role-card demo-fill" data-idx="${i}">
                <span class="avatar">${esc(d.name[0])}</span>
                <div class="txt">
                  <b>${esc(d.name)} <span class="muted small mono">${esc(d.acc)}</span></b>
                  <span>${esc(d.tag)} · ${esc(d.desc)}</span>
                </div>
              </button>
            `).join('')}
          </div>
          <div class="or">或使用账号密码登录（演示口令 Demo1234 / Admin12345）</div>
        ` : ''}
        <form id="login-form" class="col" style="gap:12px;">
          <div class="field">
            <label>学工号 / 邮箱</label>
            <div class="box"><input id="lg-acc" autocomplete="username" placeholder="如 2026001、T001 或邮箱" required /></div>
          </div>
          <div class="field">
            <label>登录密码</label>
            <div class="box"><input id="lg-pwd" type="password" autocomplete="current-password" placeholder="请输入密码（至少 8 位）" required /></div>
          </div>
          <div id="lg-err" class="notice danger" style="display:none;"></div>
          <button type="submit" class="btn btn-primary btn-block" id="lg-btn" style="padding:10px;">账密登录</button>
          <div class="between small">
            <span class="muted">连续输错 5 次密码将锁定 15 分钟</span>
            <div class="center" style="gap:4px;">
              ${showHint ? '<button type="button" class="btn-ghost btn-sm" id="lg-mail">模拟邮件箱</button>' : ''}
              <button type="button" class="btn-ghost btn-sm" id="lg-forgot">忘记密码？</button>
            </div>
          </div>
        </form>
        ${showHint ? '<div class="small muted">提示：一键演示登录与模拟邮件箱仅在 <span class="mono">SHOW_DEMO_HINT=true</span> 时启用，生产模式自动关闭。</div>' : ''}
      </div>
    </div>
  `;

  const form = root.querySelector('#login-form');
  const accEl = root.querySelector('#lg-acc');
  const pwdEl = root.querySelector('#lg-pwd');
  const errEl = root.querySelector('#lg-err');
  const btn = root.querySelector('#lg-btn');

  async function doDemoLogin(account, role) {
    errEl.style.display = 'none';
    try {
      const res = await api.post('/api/auth/demo-login', { account, role }, { ignoreAuth: true });
      setCsrfToken(res.csrf_token);
      store.setUser(res.user);
      toast(`已以演示身份登录：${res.user.name}`, 'success');
      onLoggedIn(res.user);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.style.display = 'flex';
    }
  }

  root.querySelectorAll('.demo-fill').forEach((el) => {
    el.onclick = () => {
      const d = DEMO_ACCOUNTS[Number(el.dataset.idx)];
      doDemoLogin(d.acc, d.role);
    };
  });

  const ssoBtn = root.querySelector('#lg-sso');
  if (ssoBtn) {
    ssoBtn.onclick = () => {
      openModal({
        title: '模拟校内统一身份认证（SSO Mock）',
        bodyHtml: `
          <div class="notice info small">此弹窗用于答辩/在线 Demo 演示统一身份认证回调，选择任意师生账号即签发真实后端会话与 CSRF 令牌。</div>
          <div class="col" style="gap:8px;">
            ${DEMO_ACCOUNTS.map((d, i) => `
              <button type="button" class="cand sso-pick" data-idx="${i}" style="width:100%;cursor:pointer;justify-content:space-between;align-items:center;">
                <div class="center"><span class="avatar">${esc(d.name[0])}</span><div><b>${esc(d.name)}</b> <span class="mono small muted">${esc(d.acc)}</span><div class="small muted2">${esc(d.desc)}</div></div></div>
                <span class="tag info">${esc(d.tag)}</span>
              </button>
            `).join('')}
          </div>
        `,
        onMount: (m) => {
          m.querySelectorAll('.sso-pick').forEach((b) => {
            b.onclick = () => {
              const d = DEMO_ACCOUNTS[Number(b.dataset.idx)];
              closeModal();
              doDemoLogin(d.acc, d.role);
            };
          });
        },
      });
    };
  }

  const mailBtn = root.querySelector('#lg-mail');
  if (mailBtn) mailBtn.onclick = openDemoMailboxModal;

  form.onsubmit = async (e) => {
    e.preventDefault();
    errEl.style.display = 'none';
    btn.disabled = true;
    btn.textContent = '登录中…';
    try {
      const res = await api.post('/api/auth/login', { account: accEl.value.trim(), password: pwdEl.value }, { ignoreAuth: true });
      setCsrfToken(res.csrf_token);
      store.setUser(res.user);
      toast(`欢迎回来，${res.user.name}！`, 'success');
      onLoggedIn(res.user);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.style.display = 'flex';
    } finally {
      btn.disabled = false;
      btn.textContent = '账密登录';
    }
  };

  root.querySelector('#lg-forgot').onclick = () => {
    openModal({
      title: '找回 / 重置密码',
      bodyHtml: `
        <div class="col" style="gap:12px;">
          <div class="field">
            <label>步骤 1：发送重置令牌到注册邮箱</label>
            <div class="row" style="gap:8px;">
              <input class="inp" id="rst-email" placeholder="请输入注册邮箱，如 lin@law.edu.cn" />
              <button class="btn btn-secondary nowrap" id="rst-send">发送邮件</button>
            </div>
            ${showHint ? '<div class="small muted">发送后可点击「模拟邮件箱」直接查看重置令牌。</div>' : ''}
          </div>
          <div class="divider"></div>
          <div class="field">
            <label>步骤 2：输入邮件中的重置令牌</label>
            <input class="inp" id="rst-tok" placeholder="粘贴重置令牌" />
          </div>
          <div class="field">
            <label>新密码（至少 8 位，含字母与数字）</label>
            <input class="inp" id="rst-pwd" type="password" placeholder="设置新密码" />
          </div>
        </div>
      `,
      footHtml: `
        ${showHint ? '<button class="btn btn-ghost" id="rst-mb" style="margin-right:auto;">打开模拟邮件箱</button>' : ''}
        <button class="btn btn-secondary" id="rst-cancel">取消</button>
        <button class="btn btn-primary" id="rst-ok">确认重置</button>
      `,
      onMount: (m) => {
        m.querySelector('#rst-cancel').onclick = closeModal;
        const mb = m.querySelector('#rst-mb');
        if (mb) mb.onclick = openDemoMailboxModal;
        m.querySelector('#rst-send').onclick = async () => {
          try {
            const r = await api.post('/api/auth/password-reset/request', { email: m.querySelector('#rst-email').value }, { ignoreAuth: true });
            toast(r.message, 'success', 5000);
          } catch (e) { toast(e.message, 'danger'); }
        };
        m.querySelector('#rst-ok').onclick = async () => {
          try {
            const r = await api.post('/api/auth/password-reset/confirm', {
              token: m.querySelector('#rst-tok').value,
              new_password: m.querySelector('#rst-pwd').value,
            }, { ignoreAuth: true });
            toast(r.message, 'success');
            closeModal();
          } catch (e) { toast(e.message, 'danger'); }
        };
      },
    });
  };
}
