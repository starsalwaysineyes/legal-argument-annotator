/**
 * 轻量全局状态存储。
 */
export const store = {
  user: null,
  unreadCount: 0,
  syncState: 'ok',
  syncLabel: '已就绪',
  listeners: new Set(),
  subscribe(fn) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  },
  emit(key) {
    for (const fn of this.listeners) fn(key);
  },
  setUser(u) { this.user = u; this.emit('user'); },
  setUnread(n) { this.unreadCount = n || 0; this.emit('unread'); },
  setSync(state, label) { this.syncState = state; this.syncLabel = label; this.emit('sync'); },
};

export const ROLE_LABELS = {
  ADMIN: '管理员',
  TEACHER: '教师',
  JUDGE: '裁定者',
  ANNOTATOR: '标注员',
  STUDENT: '学生',
};

export const STAGE_META = {
  PROP_ANNOTATING: { label: '命题标注中', cls: 'info', step: 0 },
  WAIT_PROP_JUDGE: { label: '待命题裁定', cls: 'warning', step: 1 },
  REL_ANNOTATING:  { label: '关系标注中', cls: 'info', step: 2 },
  WAIT_REL_JUDGE:  { label: '待关系裁定', cls: 'warning', step: 3 },
  COMPLETED:       { label: '已完成', cls: 'success', step: 4 },
};
