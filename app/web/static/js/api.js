/**
 * 统一 API 客户端（自动携带 CSRF 令牌）+ IndexedDB 离线写队列（UI11 / OP3）。
 */
const DB_NAME = 'laa_offline_db';
const STORE_NAME = 'pending_ops';

let csrfToken = '';
let onUnauthorized = null;
let onSyncState = null;

export function withBase(path) {
  if (!path) return '';
  if (/^https?:\/\//i.test(path)) return path;
  const bp = (window.__APP_CONFIG__ && window.__APP_CONFIG__.basePath) || '';
  if (!bp) return path;
  if (path.startsWith(bp + '/')) return path;
  return bp + (path.startsWith('/') ? path : '/' + path);
}

export function setCsrfToken(tok) { csrfToken = tok || ''; }
export function setApiHandlers({ unauthorized, syncState }) {
  onUnauthorized = unauthorized || null;
  onSyncState = syncState || null;
}

function notifySync(state, label) {
  if (onSyncState) onSyncState(state, label);
}

export function genOpId() {
  if (crypto && crypto.randomUUID) return crypto.randomUUID();
  return 'op_' + Date.now() + '_' + Math.random().toString(36).slice(2, 10);
}

function openDb() {
  return new Promise((resolve, reject) => {
    if (!('indexedDB' in window)) return resolve(null);
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        db.createObjectStore(STORE_NAME, { keyPath: 'id', autoIncrement: true });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function enqueueOffline(url, body, opId) {
  const db = await openDb();
  if (!db) return;
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    tx.objectStore(STORE_NAME).add({ url, body, opId, ts: Date.now() });
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

export async function getOfflineCount() {
  const db = await openDb();
  if (!db) return 0;
  return new Promise((resolve) => {
    const tx = db.transaction(STORE_NAME, 'readonly');
    const req = tx.objectStore(STORE_NAME).count();
    req.onsuccess = () => resolve(req.result || 0);
    req.onerror = () => resolve(0);
  });
}

async function rawFetch(url, options = {}) {
  const method = (options.method || 'GET').toUpperCase();
  const headers = Object.assign({}, options.headers || {});
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method) && csrfToken) {
    headers['X-CSRF-Token'] = csrfToken;
  }
  let body = options.body;
  if (body && !(body instanceof FormData) && typeof body === 'object') {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  const resp = await fetch(withBase(url), {
    method,
    headers,
    body,
    credentials: 'same-origin',
  });
  let data = null;
  const ct = resp.headers.get('content-type') || '';
  if (ct.includes('application/json')) {
    data = await resp.json().catch(() => null);
  } else {
    data = await resp.text().catch(() => '');
  }
  if (resp.status === 401 && !options.ignoreAuth && onUnauthorized) {
    onUnauthorized();
  }
  if (!resp.ok) {
    const err = new Error((data && data.message) || `请求失败（HTTP ${resp.status}）`);
    err.status = resp.status;
    err.code = (data && data.code) || 'HTTP_ERROR';
    err.details = data && data.details;
    err.data = data;
    throw err;
  }
  return data;
}

export const api = {
  get: (url, opts) => rawFetch(url, { method: 'GET', ...opts }),
  post: (url, body, opts) => rawFetch(url, { method: 'POST', body, ...opts }),
  put: (url, body, opts) => rawFetch(url, { method: 'PUT', body, ...opts }),
  patch: (url, body, opts) => rawFetch(url, { method: 'PATCH', body, ...opts }),
  delete: (url, opts) => rawFetch(url, { method: 'DELETE', ...opts }),

  /**
   * 带幂等键与离线兜底队列的 PATCH（用于标注/练习自动保存）。
   */
  async patchSafe(url, body) {
    const opId = genOpId();
    notifySync('saving', '正在保存…');
    try {
      const res = await rawFetch(url, {
        method: 'PATCH',
        body,
        headers: { 'X-Client-Op-Id': opId },
      });
      const left = await getOfflineCount();
      notifySync(left > 0 ? 'offline' : 'ok', left > 0 ? `待同步 ${left} 条` : '已保存');
      return { ok: true, data: res, queued: false };
    } catch (err) {
      if (!err.status || !navigator.onLine) {
        await enqueueOffline(url, body, opId);
        const left = await getOfflineCount();
        notifySync('offline', `离线缓存（${left}）`);
        return { ok: false, queued: true, error: err };
      }
      notifySync('error', '保存失败');
      throw err;
    }
  },
};

export async function flushOfflineQueue() {
  if (!navigator.onLine) return 0;
  const db = await openDb();
  if (!db) return 0;
  const items = await new Promise((resolve) => {
    const tx = db.transaction(STORE_NAME, 'readonly');
    const req = tx.objectStore(STORE_NAME).getAll();
    req.onsuccess = () => resolve(req.result || []);
    req.onerror = () => resolve([]);
  });
  if (!items.length) return 0;
  notifySync('saving', `同步中（${items.length}）…`);
  let flushed = 0;
  for (const it of items) {
    try {
      // 重放时去掉旧版本号，由 X-Client-Op-Id 保证幂等
      const payload = Object.assign({}, it.body);
      delete payload.version;
      await rawFetch(it.url, {
        method: 'PATCH',
        body: payload,
        headers: { 'X-Client-Op-Id': it.opId },
      });
      await new Promise((resolve) => {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        tx.objectStore(STORE_NAME).delete(it.id);
        tx.oncomplete = () => resolve();
      });
      flushed++;
    } catch (err) {
      if (!err.status) break;
      // 业务错误（如 409 已锁 / 422 冲突）移出队列避免阻塞
      if (err.status >= 400 && err.status < 500) {
        await new Promise((resolve) => {
          const tx = db.transaction(STORE_NAME, 'readwrite');
          tx.objectStore(STORE_NAME).delete(it.id);
          tx.oncomplete = () => resolve();
        });
      }
    }
  }
  const left = await getOfflineCount();
  notifySync(left > 0 ? 'offline' : 'ok', left > 0 ? `待同步 ${left} 条` : '已同步');
  return flushed;
}

window.addEventListener('online', () => { flushOfflineQueue(); });
window.addEventListener('offline', async () => {
  const left = await getOfflineCount();
  notifySync('offline', left > 0 ? `离线（${left}）` : '已离线');
});
