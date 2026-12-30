/* 业务字典与格式化函数，挂载到 window.CH.dict。 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  var CATEGORIES = { fire: '消防', electric: '用电', facility: '设施', environment: '环境卫生', lab: '实验室', traffic: '道路通行', other: '其他' };
  var SEVERITIES = { high: '高危', medium: '中危', low: '低危' };
  var PRIORITIES = { urgent: '紧急', high: '高', normal: '普通', low: '低' };
  var STATUSES = {
    pending: '待派单', dispatched: '已派单', processing: '处理中', reviewing: '待验收',
    closed: '已归档', merged: '已合并', returned: '已退回', withdrawn: '已撤回'
  };
  var ACTIONS = {
    created: '上报', ai_classified: 'AI 研判', merged: '合并上报', dispatched: '派单', accepted: '接单',
    submitted: '提交整改', rejected: '验收驳回', closed: '验收归档', comment: '补充说明',
    returned: '退回', withdrawn: '撤回', resubmitted: '重新上报',
    priority: '调整优先级', supervise: '督办提醒'
  };
  var NOTIFY = {
    task: '任务派发', merge: '上报合并', report: '上报成功', progress: '处置进展', closed: '验收归档',
    rejected: '验收驳回', review: '待验收', alert: '风险预警', comment: '补充说明', returned: '退回补充',
    supervise: '督办提醒'
  };
  var ACCOUNTABILITY_STATUSES = { pending: '待确认', confirmed: '已确认', waived: '已否决' };
  var STATUS_COLOR = {
    pending: 'var(--text3)', dispatched: 'var(--primary)', processing: 'var(--warn)', reviewing: 'var(--purple)',
    closed: 'var(--ok)', merged: 'var(--cyan)', returned: 'var(--high)', withdrawn: 'var(--text3)'
  };
  var CATEGORY_COLOR = {
    fire: 'var(--high)', electric: 'var(--warn)', facility: 'var(--primary)', environment: 'var(--ok)',
    lab: 'var(--purple)', traffic: 'var(--cyan)', other: 'var(--text3)'
  };
  var SEVERITY_COLOR = { high: 'var(--high)', medium: 'var(--warn)', low: 'var(--ok)' };
  var SEVERITY_SOFT = { high: 'var(--high-soft)', medium: 'var(--warn-soft)', low: 'var(--ok-soft)' };
  var PRIORITY_COLOR = { urgent: 'var(--high)', high: 'var(--warn)', normal: 'var(--primary)', low: 'var(--text3)' };
  var PRIORITY_SOFT = { urgent: 'var(--high-soft)', high: 'var(--warn-soft)', normal: 'var(--primary-soft)', low: 'var(--bg)' };
  var ACCOUNTABILITY_COLOR = { pending: 'var(--warn)', confirmed: 'var(--high)', waived: 'var(--text3)' };
  var ROLE_LABELS = { reporter: '上报人', agent: '处置人', admin: '管理员' };
  function pad(n) { return n < 10 ? '0' + n : '' + n; }
  function fmtTime(s) {
    if (!s) { return '—'; }
    var d = new Date(s);
    if (isNaN(d.getTime())) { return s; }
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  CH.dict = {
    CATEGORIES: CATEGORIES, SEVERITIES: SEVERITIES, PRIORITIES: PRIORITIES, STATUSES: STATUSES, ACTIONS: ACTIONS, NOTIFY: NOTIFY,
    ACCOUNTABILITY_STATUSES: ACCOUNTABILITY_STATUSES,
    STATUS_COLOR: STATUS_COLOR, CATEGORY_COLOR: CATEGORY_COLOR, SEVERITY_COLOR: SEVERITY_COLOR,
    SEVERITY_SOFT: SEVERITY_SOFT, PRIORITY_COLOR: PRIORITY_COLOR, PRIORITY_SOFT: PRIORITY_SOFT,
    ACCOUNTABILITY_COLOR: ACCOUNTABILITY_COLOR, ROLE_LABELS: ROLE_LABELS,
    categoryLabel: function (k) { return CATEGORIES[k] || '其他'; },
    severityLabel: function (k) { return SEVERITIES[k] || k; },
    priorityLabel: function (k) { return PRIORITIES[k] || k || '普通'; },
    statusLabel: function (k) { return STATUSES[k] || k; },
    actionLabel: function (k) { return ACTIONS[k] || k; },
    notifyLabel: function (k) { return NOTIFY[k] || '通知'; },
    accountabilityStatusLabel: function (k) { return ACCOUNTABILITY_STATUSES[k] || k; },
    statusColor: function (k) { return STATUS_COLOR[k] || '#86909C'; },
    catColor: function (k) { return CATEGORY_COLOR[k] || '#86909C'; },
    sevColor: function (k) { return SEVERITY_COLOR[k] || '#86909C'; },
    sevSoft: function (k) { return SEVERITY_SOFT[k] || '#F2F4F7'; },
    priorityColor: function (k) { return PRIORITY_COLOR[k] || 'var(--text3)'; },
    prioritySoft: function (k) { return PRIORITY_SOFT[k] || 'var(--bg)'; },
    accountabilityColor: function (k) { return ACCOUNTABILITY_COLOR[k] || 'var(--text3)'; },
    roleLabel: function (r) { return ROLE_LABELS[r] || '上报人'; },
    fmtTime: fmtTime
  };
})();
