/**
 * 登录页与密码找回弹窗。
 */
import { api, setCsrfToken } from '../api.js';
import { store } from '../store.js';
import { closeModal, esc, openModal, toast } from '../ui.js';

const DEMO_ACCOUNTS = [
  { acc: '2026001', pwd: 'Demo1234', name: '林同学', tag: '学生 / 标注员', desc: '命题标注、关系标注、练习与自查' },
  { acc: 'T002', pwd: 'Demo1234', name: '陈老师', tag: '裁定者 / 教师', desc: '命题/关系裁定、待专家裁决' },
  { acc: 'T001', pwd: 'Demo1234', name: '李老师', tag: '教师 / 管理员', desc: '指南、文书、任务、样例、学情、导出' },
  { acc: 'admin', pwd: 'Admin12345', name: '系统管理员', tag: '管理员', desc: '人员/班级、审计日志、备份运维' },
];

export function renderLogin(root, onLoggedIn) {
  const showHint = !!(window.__APP_CONFIG__ && window.__APP_CONFIG__.showDemoHint);
  root.innerHTML = `
    <div class="login" style="width:100%;">
      <div class="brand">
        <div class="mark">法</div>
        <h1>法律论证标注与教学支持系统</h1>
        <div class="en">Legal Argument Annotation &amp; Teaching Support System</div>
        <p>面向法学院裁判文书科研标注与课程教学的一体化平台，严格区分科研定稿快照与教学练习数据，支持版本化标签规则、多人盲标裁定与交互式论证图。</p>
        <ul class="col" style="gap:10px;margin-top:8px;">
          <li><b>●</b><span><b>四阶段单向闭环</b>：命题标注 → 命题裁定 → 关系标注 → 关系裁定 → 结构化与矢量图导出。</span></li>
          <li><b>●</b><span><b>规则跟随指南版本</b>：支持 Word / Excel / JSON 导入解析与版本对比，任务绑定后不可漂移。</span></li>
          <li><b>●</b><span><b>UI5 交互式论证图</b>：支持 S/A/J/M/I 五类关系与嵌套反对关系，一键分层自动布局。</span></li>
          <li><b>●</b><span><b>教学闭环与学情</b>：两阶段练习、自动比对归因、最近 10 次掌握度与定向练习推送。</span></li>
        </ul>
        <div class="foot">PostgreSQL 16 · Flask · 零构建原生 ES Module · Docker Compose 一键部署</div>
      </div>
      <div class="form">
        <div>
          <h2>账号登录</h2>
          <p class="muted small" style="margin-top:4px;">请使用学工号或注册邮箱登录系统</p>
        </div>
        <form id="login-form" class="col" style="gap:14px;">
          <div class="field">
            <label>学工号 / 邮箱</label>
            <div class="box"><input id="lg-acc" autocomplete="username" placeholder="如 2026001、T001 或邮箱" required /></div>
          </div>
          <div class="field">
            <label>登录密码</label>
            <div class="box"><input id="lg-pwd" type="password" autocomplete="current-password" placeholder="请输入密码（至少 8 位）" required /></div>
          </div>
          <div id="lg-err" class="notice danger" style="display:none;"></div>
          <button type="submit" class="btn btn-primary btn-block" id="lg-btn" style="padding:10px;">登 录</button>
          <div class="between small">
            <span class="muted">连续输错 5 次密码将锁定 15 分钟</span>
            <button type="button" class="btn-ghost btn-sm" id="lg-forgot">忘记密码？</button>
          </div>
        </form>
        ${showHint ? `
          <div class="or" style="margin-top:8px;">演示账号快捷填入</div>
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
          <div class="small muted">注：演示账号仅在 <span class="mono">SHOW_DEMO_HINT=true</span> 时展示，生产部署自动隐藏；邮件沙箱见 <span class="mono">http://localhost:8025</span>。</div>
        ` : ''}
      </div>
    </div>
  `;

  const form = root.querySelector('#login-form');
  const accEl = root.querySelector('#lg-acc');
  const pwdEl = root.querySelector('#lg-pwd');
  const errEl = root.querySelector('#lg-err');
  const btn = root.querySelector('#lg-btn');

  root.querySelectorAll('.demo-fill').forEach((el) => {
    el.onclick = () => {
      const d = DEMO_ACCOUNTS[Number(el.dataset.idx)];
      accEl.value = d.acc;
      pwdEl.value = d.pwd;
      form.requestSubmit();
    };
  });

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
      btn.textContent = '登 录';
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
        <button class="btn btn-secondary" id="rst-cancel">取消</button>
        <button class="btn btn-primary" id="rst-ok">确认重置</button>
      `,
      onMount: (m) => {
        m.querySelector('#rst-cancel').onclick = closeModal;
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
