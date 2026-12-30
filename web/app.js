/* 单页应用入口。暴露 window.CHAPP 供内联事件调用。 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  var D = CH.dict, API = CH.api, S = CH.state;
  var APP = document.getElementById('app');
  var MODAL = document.getElementById('modal-root');
  var TOAST = document.getElementById('toast');

  var view = { tab: 'report', list: [], filter: 'all', detail: null, detailId: 0, reporterCommentsOpen: false, prefill: null, users: [], buildings: [], diffPrev: null, diffHistoryLen: null };
  const pendingReads = new Set();
  var DRAFT_KEY = function (uid) { return 'ch_drafts_' + uid; };
  var STORAGE_USER = 'ch_user';
  var STORAGE_TOKEN = 'ch_token';
  var STORAGE_EXPIRES = 'ch_expires';
  var DEMO_ACCOUNTS = [
    { group: '管理账号', label: '超管', username: 'admin' },
    { group: '管理账号', label: '管理员', username: 'admin23' },
    { group: '管理账号', label: '保卫科主管', username: 'supervisor20' },
    { group: '管理账号', label: '后勤保障科主管', username: 'supervisor21' },
    { group: '管理账号', label: '物业服务中心主管', username: 'supervisor24' },
    { group: '管理账号', label: '实验室管理中心主管', username: 'supervisor25' },
    { group: '业务账号', label: '复核员', username: 'reviewer22' },
    { group: '业务账号', label: '上报人', username: 'reporter01' },
    { group: '业务账号', label: '处置人', username: 'agent06' }
  ];
  var handlingLogout = false;

  function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]; }); }
  function toast(msg) { TOAST.textContent = msg; TOAST.classList.remove('hidden'); clearTimeout(toast._t); toast._t = setTimeout(function () { TOAST.classList.add('hidden'); }, 2200); }
  function q(sel) { return document.querySelector(sel); }
  /** 统一挂载/重置 AI 助手（登录后显示悬浮入口；退出/切换账号清空会话） */
  function syncAssistant(resetSession) {
    if (!CH.assistant) { return; }
    if (resetSession && CH.assistant.reset) { CH.assistant.reset(); }
    if (CH.assistant.mount) { CH.assistant.mount(); }
  }
  function badge(status) { return '<span class="badge" style="color:' + D.statusColor(status) + '">' + esc(D.statusLabel(status)) + '</span>'; }
  function sevBadge(s) { return '<span class="badge" style="color:' + D.sevColor(s) + '">' + esc(D.severityLabel(s)) + '</span>'; }
  function prioBadge(p) {
    var k = p || 'normal';
    return '<span class="badge prio-badge" style="color:' + D.priorityColor(k) + '">优先级 ' + esc(D.priorityLabel(k)) + '</span>';
  }
  // 上报人视图只使用对外状态短句和动作白名单，不把内部流程名称或时间轴原文带给上报人。
  var REPORTER_STATUS = {
    pending: '已收到', dispatched: '已安排处理', processing: '处理中', reviewing: '处理完成，等待验收',
    closed: '已验收归档', merged: '已合并', returned: '已退回', withdrawn: '已撤回'
  };
  var REPORTER_PROGRESS = {
    created: '已收到上报', resubmitted: '已重新上报', dispatched: '已安排处理', accepted: '已开始处理',
    submitted: '处理完成，等待验收', rejected: '正在继续处理', closed: '已验收归档',
    returned: '已退回，待补充', withdrawn: '已撤回上报', merged: '已合并相同上报'
  };
  function reporterStatusLabel(status) { return REPORTER_STATUS[status] || '处理中'; }
  function reporterBadge(status) {
    return '<span class="badge rep-status" style="color:' + D.statusColor(status) + '">' + esc(reporterStatusLabel(status)) + '</span>';
  }
  /** 合并子事件的标题/摘要取自主事件，不能把别人的标题当成上报人原文展示。 */
  function reporterTitle(h) {
    if (h.status === 'merged' || h.merged_into_id) {
      return String(h.description || '').trim() || '已合并的上报';
    }
    return String(h.title || '').trim() || String(h.description || '').trim() || '未填写描述';
  }
  function reporterProgressLabel(action) {
    return Object.prototype.hasOwnProperty.call(REPORTER_PROGRESS, action) ? REPORTER_PROGRESS[action] : '';
  }
  function reporterProgressEvents(d, h) {
    return (d.timeline || []).filter(function (t) {
      // 合并短句只属于已合并的子事件；主事件继续处理时不能显示成“本事件已合并”。
      if (t.action === 'merged' && h.status !== 'merged') { return false; }
      return t.hazard_id === h.id && reporterProgressLabel(t.action);
    }).reverse();
  }
  function reporterCommentEvents(d, h) {
    return (d.timeline || []).filter(function (t) {
      return t.hazard_id === h.id && t.action === 'comment' && t.actor_id !== null && t.actor_id !== undefined;
    });
  }
  function reporterIsOpen(status) {
    return status === 'pending' || status === 'dispatched' || status === 'processing' || status === 'reviewing';
  }
  /** 撤回口径：本人上报且未被接单（待派单/已派单/已退回）才可撤回；多人上报的主单必须保留。 */
  function withdrawable(h) {
    if (!h || Number(h.reporter_id) !== Number(S.userId)) { return false; }
    if (Number(h.report_count || 1) > 1) { return false; }
    return h.status === 'pending' || h.status === 'dispatched' || h.status === 'returned';
  }
  /** 不可撤回的原因文案：接单后或多人主单要明确告知，而不是静默隐藏入口。 */
  function withdrawBlockedReason(h) {
    if (!h || Number(h.reporter_id) !== Number(S.userId)) { return ''; }
    if (Number(h.report_count || 1) > 1) { return '已有多人上报同一问题，为保留其他上报人的记录，本次不能撤回。'; }
    if (h.status === 'processing' || h.status === 'reviewing') { return '问题已被接单处理，不能撤回。'; }
    return '';
  }
  /** 验收与退回补充须由其他管理人员处理。 */
  function ownLock(h, action) {
    if (!h || Number(h.reporter_id) !== Number(S.userId)) { return ''; }
    if (action === 'verify') { return '本人上报的问题不能自行验收或驳回，请由其他主管或管理员验收。'; }
    if (action === 'return') { return '本人上报的问题不能自行退回补充，请由其他主管或管理员处理。'; }
    return '';
  }
  function reporterCanComment(h) {
    return S.user.role === 'reporter' && h.reporter_id === S.userId && reporterIsOpen(h.status);
  }
  /** 开放态显示可写的补充说明；退回只走重提；归档等其他状态仅保留已有沟通历史。 */
  function reporterShowCommunication(d, h) {
    if (S.user.role !== 'reporter' || h.reporter_id !== S.userId) { return false; }
    if (reporterCanComment(h)) { return true; }
    return h.status !== 'returned' && reporterCommentEvents(d, h).length > 0;
  }
  /** 只返回本人事件最近一次真实退回原因；优先读取时间轴 payload，兼容旧版文本前缀。 */
  function reporterReturnReason(d) {
    var h = d && d.hazard;
    if (!h || h.reporter_id !== S.userId || h.status !== 'returned') { return ''; }
    var events = (d.timeline || []).filter(function (t) { return t.hazard_id === h.id && t.action === 'returned'; });
    var last = events[events.length - 1];
    if (!last) { return ''; }
    try {
      var payload = JSON.parse(last.payload_json || '{}');
      if (payload && typeof payload.reason === 'string' && payload.reason.trim()) { return payload.reason.trim(); }
    } catch (e) { /* 旧时间轴可能没有 payload，回退到文本 */ }
    return String(last.content || '').replace(/^退回补充：/, '').trim();
  }

  const paths = {
    mark: 'M12 2 3 6v6q1 7 9 10 8-3 9-10V6Z M7 11l5-3 5 3M9 12v4m6-4v4m-3-4v5',
    overview: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
    list: 'M4 5h1m4 0h11M4 12h1m4 0h11M4 19h1m4 0h11',
    map: 'M2 6l7-3 6 3 7-3v15l-7 3-6-3-7 3zM9 3v15m6-12v15',
    team: 'M15 21v-2a6 5 0 0 0-12 0v2M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M17 4q6 3 0 7m1 4q4 1 3 6',
    msg: 'M3 5h18v14H3zM3 6l9 7 9-7', report: 'M4 3h16v18H4zM8 12h8m-4-4v8',
    my: 'M5 3h14v18H5zM9 8h6m-6 4h6m-6 4h3', drafts: 'M3 6h7l2 2h9v12H3z',
    tasks: 'M8 5H4v16h16V5h-4M8 3h8v4H8zM8 14l3 3 5-6',
    reviews: 'M9 4H5v16h14V8l-4-4zM9 4v4H5m4 3h6m-6 4h6',
    'my-reviews': 'M12 3a9 9 0 1 0 9 9M12 8v4l3 2M21 3v6h-6',
    supervision: 'M12 2 3 6v6q1 7 9 10 8-3 9-10V6Z M12 8v4m0 3v.5',
    accounts: 'M12 12a4 4 0 1 0-4-4 4 4 0 0 0 4 4zm0 2c-4 0-7 2-7 5v1h14v-1c0-3-3-5-7-5z',
    audit: 'M5 4h14v16H5zM8 8h8M8 12h8M8 16h5M3 7h2M3 12h2M3 17h2',
    sensors: 'M12 3a9 9 0 0 1 9 9H3a9 9 0 0 1 9-9zM12 12l4-4M7 21h10',
    'ai-configs': 'M12 2l1.9 5.1L19 9l-5.1 1.9L12 16l-1.9-5.1L5 9l5.1-1.9zM19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z',
    exit: 'M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5', back: 'M20 12H4m7-7-7 7 7 7',
    system: 'M2 4h20v13H2zM12 17v4m-4 0h8', dark: 'M20 15A9 9 0 0 1 9 3a9 9 0 1 0 11 12Z',
    light: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1',
    chat: 'M3 4h18v14H9l-6 4zM8 9h8m-8 4h5', photo: 'M3 7h5l2-3h4l2 3h5v13H3zM16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0'
  };
  function icon(name) {
    return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
  }
  CH.icon = icon;
  function themePicker() {
    return '<div class="themes" role="group" aria-label="外观">' + [['system','跟随系统'],['light','浅色'],['dark','深色']].map(([key,label]) =>
      `<button title="${label}" aria-label="${label}" aria-pressed="${document.documentElement.dataset.mode === key}" data-mode-choice="${key}">${icon(key)}</button>`).join('') + '</div>';
  }
  const brand = `<div class="brand">${icon('mark')}校园安全工作台</div>`;

  // ---------------- 登录 ----------------
  /** 登录后的默认标签：按 permissions 决定，避免进入无权限页面。 */
  function defaultTabForRole(user) {
    var role = user && user.role;
    var p = CH.perm.of(user);
    if (role === 'agent') { return 'tasks'; }
    if (role === 'admin') {
      if (p.can_view_reports) { return 'overview'; }
      if (p.can_review_decide) { return 'reviews'; }
      if (p.can_manage_users) { return 'accounts'; }
      if (p.can_view_audit) { return 'audit'; }
      return 'msg';
    }
    return 'report';
  }

  function saveSession(user, token, expiresAt) {
    S.user = user; S.userId = user ? user.id : 0; S.token = token || ''; S.expiresAt = expiresAt || '';
    if (API.setSession) { API.setSession(user, token, expiresAt); }
    try {
      localStorage.setItem(STORAGE_USER, JSON.stringify(user));
      localStorage.setItem(STORAGE_TOKEN, token || '');
      localStorage.setItem(STORAGE_EXPIRES, expiresAt || '');
    } catch (e) {}
  }

  function clearLocalSession() {
    pendingReads.clear();
    S.user = null; S.userId = 0; S.token = ''; S.expiresAt = '';
    if (API.clearSession) { API.clearSession(); }
    try {
      localStorage.removeItem(STORAGE_USER);
      localStorage.removeItem(STORAGE_TOKEN);
      localStorage.removeItem(STORAGE_EXPIRES);
    } catch (e) {}
  }

  function renderLogin(message) {
    disposePhotos(APP);
    var demoGroups = [];
    DEMO_ACCOUNTS.forEach(function (a, i) {
      var last = demoGroups[demoGroups.length - 1];
      if (!last || last.label !== (a.group || '')) { last = { label: a.group || '', items: [] }; demoGroups.push(last); }
      last.items.push(i);
    });
    var demoHtml = demoGroups.map(function (g) {
      return '<div class="demo-group">' +
        (g.label ? '<div class="demo-group-title">' + esc(g.label) + '</div>' : '') +
        '<div class="demo-chips">' + g.items.map(function (i) {
          var a = DEMO_ACCOUNTS[i];
          return '<button type="button" class="demo-chip" onclick="CHAPP.fillDemo(' + i + ')">' +
            '<span class="demo-chip-text">' + esc(a.label) + ' · ' + esc(a.username) + '</span></button>';
        }).join('') + '</div></div>';
    }).join('');
    APP.innerHTML = `<main class="login-wrap"><header>${brand}${themePicker()}</header>
      <div class="login-box"><section><form id="login-form"><h1>账号登录</h1><p class="muted">使用校园安全平台账号进入工作台</p>` +
      '<div id="login-error" class="login-error' + (message ? '' : ' hidden') + '">' + esc(message || '') + '</div>' +
      '<label class="field"><span>登录账号</span><input class="input" id="login-username" autocomplete="username" placeholder="请输入登录账号" /></label>' +
      '<label class="field"><span>密码</span><input class="input" id="login-password" type="password" autocomplete="current-password" placeholder="请输入密码" /></label>' +
      '<button class="btn primary block" id="login-submit" type="submit">登 录</button></form>' +
      '</section><aside><h2>演示账号</h2><p class="muted small">选择角色只填入账号。请手动输入本机初始化时设置的密码，演示时勿上传个人信息。</p>' +
      '<div class="demo-groups">' + demoHtml + '</div></aside></div></main>';
    q('#login-form').addEventListener('submit', ev => {
      ev.preventDefault();
      submitLogin();
    });
  }

  function fillDemo(index) {
    var a = DEMO_ACCOUNTS[index];
    if (!a) { return; }
    var u = q('#login-username'), p = q('#login-password'), err = q('#login-error');
    if (u) { u.value = a.username; }
    if (p) { p.value = ''; p.focus(); }
    if (err) { err.textContent = ''; err.classList.add('hidden'); }
  }

  function loginError(msg) {
    var err = q('#login-error');
    if (!err) { return; }
    err.textContent = msg || '';
    if (msg) { err.classList.remove('hidden'); } else { err.classList.add('hidden'); }
  }

  async function submitLogin() {
    var uEl = q('#login-username'), pEl = q('#login-password'), btn = q('#login-submit');
    var username = ((uEl && uEl.value) || '').trim();
    var password = (pEl && pEl.value) || '';
    if (!username) { loginError('请输入登录账号'); return; }
    if (!password) { loginError('请输入密码'); return; }
    if (btn) { btn.disabled = true; btn.textContent = '登录中…'; }
    loginError('');
    try {
      var res = await API.authLogin(username, password);
      saveSession(res.user, res.token, res.expires_at);
      view.tab = defaultTabForRole(res.user);
      view.filter = 'all';
      renderShell();
      syncAssistant(true);
    } catch (e) {
      loginError((e && e.message) || '账号或密码错误');
      if (btn) { btn.disabled = false; btn.textContent = '登 录'; }
    }
  }

  async function logout() {
    if (handlingLogout) { return; }
    handlingLogout = true;
    try { await API.authLogout(); } catch (e) { /* 令牌已失效也继续清本机 */ }
    clearLocalSession();
    view.tab = 'report'; view.filter = 'all'; view.list = []; view.detail = null; view.detailId = 0; view.reporterCommentsOpen = false; view.prefill = null; view.diffPrev = null; view.diffHistoryLen = null;
    closeModal();
    handlingLogout = false;
    renderLogin('');
    syncAssistant(true);
  }

  function handleUnauthorized(message) {
    if (handlingLogout) { return; }
    handlingLogout = true;
    clearLocalSession();
    view.tab = 'report'; view.filter = 'all'; view.list = []; view.detail = null; view.detailId = 0; view.reporterCommentsOpen = false; view.prefill = null; view.diffPrev = null; view.diffHistoryLen = null;
    closeModal();
    renderLogin(message || '登录已失效，请重新登录');
    syncAssistant(true);
    handlingLogout = false;
  }

  // ---------------- 外壳 ----------------
  const reportTabs = [['my', '我的上报'], ['report', '上报'], ['drafts', '草稿箱'], ['my-reviews', '我的复核']];
  function isAdminTab(tab) { return tab === 'overview' || tab === 'list' || tab === 'map' || tab === 'team' || tab === 'reviews' || tab === 'supervision' || tab === 'accounts' || tab === 'audit' || tab === 'ai-configs'; }

  /** 导航按权限裁剪：看板/事件/地图/人员需 can_view_reports；复核页需 can_review_decide；督办页需 can_view_accountability。 */
  function navTabs() {
    var r = S.user.role, p = CH.perm.of(S.user);
    var tabs = [];
    if (r === 'agent') { tabs.push(['tasks', '任务']); }
    else if (r === 'admin') {
      if (p.can_view_reports) { tabs.push(['overview', '总览看板'], ['list', '事件列表'], ['map', '校园地图'], ['team', '处置人员']); }
      if (p.can_view_sensors) { tabs.push(['sensors', '传感器']); }
      if (p.can_manage_users) { tabs.push(['accounts', '账号']); }
      if (p.can_view_audit) { tabs.push(['audit', '操作记录']); }
      if (p.can_manage_config && p.is_super) { tabs.push(['ai-configs', 'AI 配置']); }
      if (p.can_review_decide) { tabs.push(['reviews', '复核']); }
      if (p.can_view_accountability) { tabs.push(['supervision', '督办']); }
    }
    // 上报人保留原有导航；管理和处置角色将个人工作区收在一个入口内。
    if (r === 'reporter') { tabs.push(['report', '上报'], ['my', '我的上报'], ['drafts', '草稿箱'], ['my-reviews', '我的复核']); }
    else { tabs.push(['my', '我的上报']); }
    if (r !== 'admin' && p.can_view_sensors) { tabs.push(['sensors', '传感器']); }
    tabs.push(['msg', '消息']);
    return tabs;
  }

  // 列表拒绝访问时仅撤掉入口，保留传感器页面的错误说明；下次登录重新获取权限。
  function onSensorAccessRevoked() {
    if (!S.user) { return; }
    S.user.permissions = Object.assign({}, S.user.permissions, { can_view_sensors: false });
    var button = q('.rail nav [data-tab="sensors"]');
    if (button) { button.remove(); }
  }

  function renderShell(detail = false) {
    disposePhotos(APP);
    const previousNav = q('.rail nav');
    const scrollLeft = previousNav?.scrollLeft || 0, scrollTop = previousNav?.scrollTop || 0;
    const links = navTabs();
    const personal = reportTabs.find(([key]) => key === view.tab);
    const grouped = personal && S.user.role !== 'reporter';
    const active = grouped ? 'my' : view.tab;
    const tabs = links.map(([key,label]) => `<button data-tab="${key}" ${key === active ? 'aria-current="page"' : ''} onclick="CHAPP.go('${key}')">${icon(key)}${label}</button>`).join('');
    const current = grouped ? personal : links.find(([key]) => key === active);
    const reportNav = !detail && grouped ? `<nav class="report-nav tabs" aria-label="个人上报">${reportTabs.map(([key,label]) =>
      `<button class="chip${key === view.tab ? ' active' : ''}" data-tab="${key}" ${key === view.tab ? 'aria-current="page"' : ''} onclick="CHAPP.go('${key}')">${icon(key)}${label}</button>`).join('')}</nav>` : '';
    const heading = detail ? `<button class="back" onclick="CHAPP.go('${view.tab}')">${icon('back')}返回</button>事件详情` : current ? current[1] : '事件列表';
    APP.innerHTML = `<div class="workspace">
      <aside class="rail">${brand}<nav aria-label="工作台" class="${links.length > 9 ? 'compact-nav' : ''}">${tabs}</nav>
        <footer><div><b>${esc(S.user.name)}</b><small>${esc(CH.perm.label(S.user))}</small></div>
          <button title="退出登录" aria-label="退出登录" onclick="CHAPP.logout()">${icon('exit')}</button></footer>
      </aside>
      <main class="container"><header class="page-head"><h1>${heading}</h1>${themePicker()}</header>${reportNav}
        <div id="${detail ? 'detail' : 'view'}" class="page-${detail ? 'detail' : view.tab}"></div>
      </main></div>`;
    const nav = q('.rail nav');
    nav.scrollLeft = scrollLeft;
    nav.scrollTop = scrollTop;
    nav.querySelector('[aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    window.scrollTo(0, 0);
    if (!detail) route();
  }

  function go(tab) {
    var allowed = navTabs().concat(reportTabs).map(function (t) { return t[0]; });
    var next = allowed.indexOf(tab) >= 0 ? tab : (allowed[0] || 'msg');
    if (next !== view.tab) { view.filter = 'all'; view.prefill = null; }
    view.tab = next;
    renderShell();
  }
  /** 助手写操作完成后刷新当前视图；用户正在输入的字段、草稿和打开中的弹层一律不覆盖。 */
  function hasEditingFields(root) {
    if (!root) { return true; }
    var active = document.activeElement;
    if (active && root.contains(active) && active.matches('input, textarea, select, [contenteditable="true"]')) { return true; }
    var fields = root.querySelectorAll('input, textarea, [contenteditable="true"]');
    for (var i = 0; i < fields.length; i++) {
      var field = fields[i];
      if (['checkbox', 'radio', 'button', 'submit', 'reset', 'range', 'color'].includes(field.type)) { continue; }
      if (field.isContentEditable ? field.textContent : field.value) { return true; }
    }
    return false;
  }
  function refreshAfterAssistant(hazardId) {
    if (MODAL.childElementCount || q('dialog[open]')) { return; }
    var id = Number(hazardId) || 0;
    var viewRoot = q('#view');
    if (viewRoot && viewRoot.isConnected) {
      var refreshable = ['my', 'tasks', 'msg', 'overview', 'list', 'team', 'map', 'supervision', 'audit'];
      if (refreshable.indexOf(view.tab) >= 0 && !hasEditingFields(viewRoot)) { return route(); }
      return;
    }
    var detailRoot = q('#detail');
    var current = view.detail && view.detail.hazard;
    if (detailRoot && id && Number(view.detailId) === id && current && Number(current.id) === id && !hasEditingFields(detailRoot)) {
      return openDetail(id);
    }
  }
  function route() {
    if (view.tab === 'sensors') {
      if (!CH.perm.of().can_view_sensors) { return go(defaultTabForRole(S.user)); }
      if (CH.sensors && CH.sensors.show) { return CH.sensors.show('sensors'); }
      q('#view').innerHTML = '<div class="banner warn">传感器模块未加载，请刷新后重试。</div>';
      return;
    }
    if (S.user && S.user.role === 'admin' && isAdminTab(view.tab)) {
      if ((view.tab === 'accounts' || view.tab === 'audit') && CH.org && CH.org.show) { return CH.org.show(view.tab); }
      if (view.tab === 'ai-configs' && CH.aiSettings && CH.aiSettings.show) { return CH.aiSettings.show('ai-configs'); }
      if (CH.admin && CH.admin.show) { return CH.admin.show(view.tab); }
      return;
    }
    if (view.tab === 'report') { return renderReport(); }
    if (view.tab === 'my-reviews') { return renderMyReviews(); }
    if (view.tab === 'msg') { return renderMessages(); }
    if (view.tab === 'drafts') { return renderDrafts(); }
    return renderList(view.tab);
  }

  // ---------------- 列表 ----------------
  function listFilters(kind) {
    if (kind === 'my') { return [['all', '全部'], ['returned', '已退回'], ['processing', '处理中'], ['closed', '已归档'], ['merged', '已合并']]; }
    if (kind === 'tasks') { return [['dispatched', '待接单'], ['processing', '处理中'], ['reviewing', '待验收'], ['closed', '已归档']]; }
    return [['pending', '待派单'], ['dispatched', '已派单'], ['processing', '处理中'], ['reviewing', '待验收'], ['closed', '已归档']];
  }
  function inKind(kind, key, h) {
    if (key === 'all') { return true; }
    if (key === 'processing') {
      if (kind === 'all') { return h.status === 'dispatched' || h.status === 'processing' || h.status === 'reviewing'; }
      return h.status === 'dispatched' || h.status === 'processing' || h.status === 'reviewing';
    }
    return h.status === key;
  }

  async function renderList(kind) {
    var v = q('#view');
    v.innerHTML = '<div class="empty">加载中…</div>';
    var query = { page: 1, size: 50 };
    if (kind === 'my') { query.reporter_id = S.userId; query.include_merged = true; }
    else if (kind === 'tasks') { query.assignee_id = S.userId; }
    else { query.include_merged = false; }
    try {
      const [data, notices] = await Promise.all([API.listHazards(query), currentNotifications(v).catch(() => [])]);
      if (!v.isConnected) return;
      const unread = new Set(notices.filter(n => !n.is_read).map(n => n.hazard_id));
      view.list = (data.list || []).filter(h => kind !== 'my' || h.reporter_id === S.userId);
      var filters = listFilters(kind);
      var chipsHtml = filters.map(function (f) {
        var cnt = view.list.filter(function (h) { return inKind(kind, f[0], h); }).length;
        return '<button class="chip ' + (view.filter === f[0] ? 'active' : '') + '" onclick="CHAPP.setFilter(\'' + f[0] + '\')">' + f[1] + ' ' + cnt + '</button>';
      }).join('');
      var items = view.list.filter(function (h) { return inKind(kind, view.filter, h); });
      var reporterView = kind === 'my' && S.user.role === 'reporter';
      var listHtml = items.length ? items.map(function (h) {
        var hasUnread = unread.has(h.id) || unread.has(h.merged_into_id);
        return reporterView ? reporterCard(h, hasUnread) : card(h, hasUnread);
      }).join('') : '<div class="empty">该分类下暂无事件</div>';
      v.innerHTML = '<div class="tabs" style="margin-top:10px">' + chipsHtml + '</div><div class="list">' + listHtml + '</div>';
    } catch (e) { v.innerHTML = '<div class="banner warn">加载失败：' + esc(e.message) + '</div>'; }
  }
  function setFilter(k) { view.filter = k; route(); }

  function card(h, unread) {
    const hint = unread ? '<span class="badge" style="color:var(--primary)">未读</span>' : '';
    var ov = (h.overdue && h.status !== 'closed' && h.status !== 'merged') ? '<span class="overdue">已超时</span>' : (h.deadline_at ? '<span>截止 ' + D.fmtTime(h.deadline_at) + '</span>' : '');
    var merged = h.status === 'merged' ? '<div class="small" style="color:var(--text3);margin-top:4px">已合并至主事件</div>' : '';
    return '<div class="hz-card" role="button" tabindex="0" onkeydown="if(event.key===\'Enter\')this.click()" onclick="CHAPP.openDetail(' + (h.merged_into_id || h.id) + ')">' +
      '<div class="row"><span class="tag" style="background:var(--primary-soft);color:var(--primary)">' + esc(h.code) + '</span>' +
      hint + sevBadge(h.severity) + prioBadge(h.priority) + badge(h.status) + '<div class="spacer"></div>' + ov + '</div>' +
      '<div class="title">' + esc(h.title) + '</div>' +
      '<div class="meta"><span>' + esc(h.building_name || '') + (h.location_detail ? ' · ' + esc(h.location_detail) : '') + '</span><span>' + D.categoryLabel(h.category) + '</span><span>' + D.fmtTime(h.created_at) + '</span></div>' +
      merged + '</div>';
  }

  /** 上报人列表：仅本人描述/位置/状态/时间，去掉等级、优先级、超时、处置人、内部流程标签。 */
  function reporterCard(h, unread) {
    const hint = unread ? '<span class="badge" style="color:var(--primary)">未读</span>' : '';
    const merged = (h.status === 'merged' || h.merged_into_id) ? '<div class="small rep-merged-hint">已合并，点击查看处理进度</div>' : '';
    return '<div class="hz-card rep-card" role="button" tabindex="0" onkeydown="if(event.key===\'Enter\')this.click()" onclick="CHAPP.openDetail(' + (h.merged_into_id || h.id) + ')">' +
      '<div class="row"><span class="tag" style="background:var(--primary-soft);color:var(--primary)">' + esc(h.code) + '</span>' +
      reporterBadge(h.status) + hint + '<div class="spacer"></div></div>' +
      '<div class="title">' + esc(reporterTitle(h)) + '</div>' +
      '<div class="meta"><span>' + esc(h.building_name || '') + (h.location_detail ? ' · ' + esc(h.location_detail) : '') + '</span><span>' + D.fmtTime(h.created_at) + '</span></div>' +
      merged + '</div>';
  }

  // ---------------- 上报 ----------------
  async function renderReport() {
    var v = q('#view');
    v.innerHTML = '<div class="card"><div class="empty">加载楼栋…</div></div>';
    try {
      if (!view.buildings.length) { view.buildings = await API.listBuildings(); }
    } catch (e) { v.innerHTML = '<div class="banner warn">楼栋加载失败：' + esc(e.message) + '</div>'; return; }
    var pf = view.prefill || {};
    var isResubmit = !!pf.resubmitId;
    var opts = view.buildings.map(function (b) { return '<option value="' + b.id + '"' + (pf.buildingId === b.id ? ' selected' : '') + '>' + esc(b.name) + '</option>'; }).join('');
    var overview = '';
    if (isResubmit) {
      overview = '<div class="banner warn">此上报被退回，可补充后重新提交。</div>' + (pf.reason ? '<div class="banner info">退回原因：' + esc(pf.reason) + '</div>' : '');
    }
    v.innerHTML = overview +
      `<div class="report-layout"><section class="card"><h2>${icon('my')}隐患信息</h2><label class="field"><span>隐患描述 * <span id="counter">${(pf.description || '').length} / 200</span></span><textarea id="r-desc" maxlength="200" placeholder="描述现场情况、可能的风险及影响范围">${esc(pf.description || '')}</textarea></label>` +
      '<div class="row gap"><label class="field" style="flex:1"><span>楼栋 *</span><select id="r-building">' + opts + '</select></label>' +
      '<label class="field" style="flex:1"><span>位置补充</span><input class="input" id="r-loc" maxlength="100" value="' + esc(pf.location || '') + '" placeholder="如二楼东侧楼梯口" /></label></div>' +
      `</section><aside class="card"><h2>${icon('photo')}现场照片</h2>
       <label class="upload">在确保安全的前提下拍摄现场<input type="file" id="r-files" accept="image/*" multiple /></label>
       <p class="small muted">最多 3 张，每张不超过 8 MB，点击照片可放大</p><div class="photos" id="preview"></div></aside>
       <footer><span class="muted small">提交后可在“我的上报”查看进度</span><button class="btn primary" id="r-submit" onclick="CHAPP.submitReport(${isResubmit ? pf.resubmitId : 0})">${isResubmit ? '重新提交上报' : '提交上报'}</button></footer></div>`;
    const counter = v.querySelector('#counter');
    v.querySelector('#r-desc').oninput = e => { counter.textContent = e.target.value.length + ' / 200'; };
    bindPhotoInput(v.querySelector('#r-files'), v.querySelector('#preview'));
    if (isResubmit) { loadReportGuidance(pf.resubmitId, v); }
  }

  async function loadReportGuidance(id, target) {
    try {
      var g = await API.guidance(id, 'report', false);
      var box = document.createElement('div'); box.className = 'card'; box.style.marginTop = '10px';
      box.innerHTML = '<h4 style="margin:0 0 6px">完善建议 <span class="small muted">[' + (g.source === 'model' ? 'AI' : '规则建议') + ']</span></h4>' +
        '<ul class="ticks">' + (g.suggestions || []).map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('') + '</ul>';
      target.prepend(box);
    } catch (e) { /* ignore */ }
  }

  function filesToForm(filesInput, field) {
    var fd = new FormData();
    if (filesInput && filesInput.files) { for (var i = 0; i < filesInput.files.length; i++) { fd.append(field, filesInput.files[i]); } }
    return fd;
  }

  async function submitReport(resubmitId) {
    var desc = (q('#r-desc').value || '').trim();
    if (!desc) { return toast('请填写隐患描述'); }
    var bid = parseInt(q('#r-building').value, 10);
    var loc = (q('#r-loc').value || '').trim();
    var btn = q('#r-submit'); btn.disabled = true; btn.textContent = '提交中…';
    try {
      var fd = new FormData();
      fd.append('description', desc); fd.append('building_id', String(bid));
      fd.append('location_detail', loc); fd.append('reporter_id', String(S.userId));
      var fi = q('#r-files'); if (fi && fi.files) { for (var i = 0; i < fi.files.length; i++) { fd.append('images', fi.files[i]); } }
      var res = resubmitId ? await API.resubmit(resubmitId, fd) : await API.createHazard(fd);
      view.prefill = null;
      toast(resubmitId ? '已重新提交' : '上报成功');
      view.tab = 'my'; view.filter = 'all'; renderShell();
    } catch (e) { toast(e.message); btn.disabled = false; btn.textContent = resubmitId ? '重新提交上报' : '提交上报'; }
  }

  // ---------------- 详情 ----------------
  async function openDetail(id) {
    if (view.detailId !== id) { view.detailId = id; view.reporterCommentsOpen = false; view.diffPrev = null; view.diffHistoryLen = null; }
    renderShell(true);
    const target = q('#detail');
    target.innerHTML = '<div class="empty">加载中…</div>';
    try {
      var d = await API.detail(id);
      if (!target.isConnected) return;
      view.detail = d;
      renderDetail(d);
      const read = markDetailRead(d);
      pendingReads.add(read);
      try { await read; }
      catch (e) { if (target.isConnected) toast('已读状态同步失败，请稍后重试'); }
      finally { pendingReads.delete(read); }
    } catch (e) { target.innerHTML = '<div class="banner warn">加载失败：' + esc(e.message) + '</div>'; }
  }

  function renderDetail(d) {
    if (S.user.role === 'reporter') { return renderReporterDetail(d); }
    var target = q('#detail');
    if (target) { target.classList.remove('reporter-detail'); }
    var h = d.hazard;
    var p = CH.perm.of(S.user);
    // 与移动端一致：主管（is_supervisor && !is_super）不展示 AI 研判/决策卡片。
    var hideAi = p.is_supervisor && !p.is_super;
    var history = Array.isArray(d.rectify_history) ? d.rectify_history : [];
    // 审核角色（主管/管理员，can_verify）在待验收或存在多轮整改时使用精简审核视图；其余场景保持原结构。
    var compact = !!(p.can_verify && (h.status === 'reviewing' || history.length >= 2));
    if (target) { target.classList.toggle('reviewer-detail', compact); }
    if (compact) { return renderReviewerDetail(d, h, p, hideAi, history); }
    var html = '<div class="card">' + '<div class="row wrap"><span class="tag" style="background:var(--primary-soft);color:var(--primary)">' + esc(h.code) + '</span>' + sevBadge(h.severity) + prioBadge(h.priority) + badge(h.status) + '<div class="spacer"></div>' + (h.overdue ? '<span class="overdue">已超时</span>' : '') + '</div>' +
      '<h3 style="margin:8px 0">' + esc(h.title) + '</h3>' +
      '<div class="muted small">' + esc(h.building_name || '') + (h.location_detail ? ' · ' + esc(h.location_detail) : '') + ' · ' + D.categoryLabel(h.category) + '</div>' +
      '<div class="muted small" style="margin-top:4px">上报人：' + esc(h.reporter_name) + ' · 处置人：' + esc(h.assignee_name || '待派单') + (h.department ? '（' + esc(h.department) + '）' : '') + '</div>' +
      priorityEditor(h) +
      '<p style="margin:10px 0 0">' + esc(h.description) + '</p>' + renderPhotos(d.images) + '</div>';
    html = '<section>' + html + actionsRow(h, d);
    html += ((!hideAi && d.ai_result) ? aiCard(d.ai_result) : '') + '</section><aside>';
    html += '<div class="card"><h4 style="margin:0 0 8px">时间轴</h4><div class="tl">' + (d.timeline || []).map(function (t) {
      return '<div class="tl-item"><div class="t-head">' + esc(t.actor_name) + ' · ' + D.actionLabel(t.action) + ' · ' + D.fmtTime(t.created_at) + '</div><div>' + esc(t.content) + '</div></div>';
    }).join('') + '</div></div>';
    html += '<div class="card"><label class="field"><span>补充说明</span><textarea id="c-text" maxlength="200" placeholder="输入补充说明"></textarea></label><button class="btn primary" onclick="CHAPP.addComment(' + h.id + ')">发送</button></div>';
    q('#detail').innerHTML = html + '</aside>';
  }

  /** 审核精简视图：核心信息 → 操作栏 → 整改对比（多轮时）→ 默认收起的“更多信息”。 */
  function renderReviewerDetail(d, h, p, hideAi, history) {
    var target = q('#detail');
    var id = Number(h.id) || 0;
    // 历次版本数量变化（例如驳回后重新提交）时回到默认的“紧邻上一次”对比。
    if (view.diffHistoryLen !== history.length) { view.diffPrev = null; view.diffHistoryLen = history.length; }
    var prio = priorityEditor(h);
    var reviewReq = canRequestReviewNow(h, d);
    var showAi = !hideAi && !!d.ai_result;
    // 多轮整改时“整改后照片”由对比卡按版本展示，核心卡只保留现场照片，避免重复堆叠；
    // 仅一轮提交（无对比卡）时保留全部照片，确保审核人能看到本次整改结果。
    var coreImages = d.images || [];
    if (history.length >= 2) {
      coreImages = coreImages.filter(function (im) { return im && im.kind !== 'after'; });
    }
    var core = '<div class="card review-core">' +
      '<div class="row wrap"><span class="tag" style="background:var(--primary-soft);color:var(--primary)">' + esc(h.code) + '</span>' + sevBadge(h.severity) + prioBadge(h.priority) + badge(h.status) + '<div class="spacer"></div>' + (h.overdue ? '<span class="overdue">已超时</span>' : '') + '</div>' +
      '<h3 style="margin:8px 0">' + esc(h.title) + '</h3>' +
      '<div class="muted small">' + esc(h.building_name || '') + (h.location_detail ? ' · ' + esc(h.location_detail) : '') + ' · ' + D.categoryLabel(h.category) + '</div>' +
      '<div class="muted small" style="margin-top:4px">上报人：' + esc(h.reporter_name) + ' · 处置人：' + esc(h.assignee_name || '待派单') + (h.department ? '（' + esc(h.department) + '）' : '') + '</div>' +
      '<p style="margin:10px 0 0">' + esc(h.description) + '</p>' + renderPhotos(coreImages) + '</div>';
    var more = '<details class="card review-more">' +
      '<summary><span>更多信息</span><span class="muted small">审核辅助信息</span></summary>' +
      '<div class="review-more-body">' +
      '<section class="review-more-section"><h4>时间轴</h4>' + timelineEventsHtml(reviewerTimelineEvents(d)) + '</section>' +
      '<section class="review-more-section"><h4>补充说明</h4><label class="field"><span>补充说明</span><textarea id="c-text" maxlength="200" placeholder="输入补充说明"></textarea></label><button class="btn primary" onclick="CHAPP.addComment(' + id + ')">发送</button></section>' +
      (prio ? '<section class="review-more-section"><h4>优先级设置</h4>' + prio + '</section>' : '') +
      (reviewReq ? '<section class="review-more-section"><h4>复核申请</h4><p class="muted small">对 AI 研判或处置建议有疑问时，可提交人工复核。</p><button class="btn ghost" onclick="CHAPP.openReviewRequest(' + id + ')">申请复核</button></section>' : '') +
      (showAi ? '<section class="review-more-section"><h4>AI 研判</h4>' + aiCard(d.ai_result) + '</section>' : '') +
      '</div></details>';
    target.innerHTML = '<section>' + core + actionsRow(h, d, { omitReviewRequest: true }) + rectifyCompareCard(d, h) + more + '</section>';
  }

  /** 审核视图时间轴：去掉 AI 研判与自动派单引擎记录，保留人工操作、整改提交、验收、评论等。 */
  function reviewerTimelineEvents(d) {
    return (d.timeline || []).filter(function (t) {
      if (!t) { return false; }
      if (t.action === 'ai_classified') { return false; }
      if (t.action === 'dispatched') {
        var auto = t.actor_name === '自动派单引擎' || t.actor_id === null || t.actor_id === undefined;
        if (auto) { return false; }
      }
      return true;
    });
  }

  function timelineEventsHtml(events) {
    if (!events || !events.length) { return '<div class="muted small">暂无时间轴记录</div>'; }
    return '<div class="tl">' + events.map(function (t) {
      return '<div class="tl-item"><div class="t-head">' + esc(t.actor_name) + ' · ' + D.actionLabel(t.action) + ' · ' + D.fmtTime(t.created_at) + '</div><div>' + esc(t.content) + '</div></div>';
    }).join('') + '</div>';
  }

  function canRequestReviewNow(h, d) {
    var p = CH.perm.of(S.user);
    return !!(p.can_request_review && d && d.ai_result && h.status !== 'closed' && h.status !== 'merged' && h.status !== 'withdrawn');
  }

  // ---------------- 整改历次提交对比（审核） ----------------
  /** 字符级 LCS 差异：返回 ops（same/add/del）与新增/删除字数。 */
  function diffChars(prevText, curText) {
    var a = Array.from(String(prevText == null ? '' : prevText));
    var b = Array.from(String(curText == null ? '' : curText));
    var start = 0;
    while (start < a.length && start < b.length && a[start] === b[start]) { start++; }
    var endA = a.length, endB = b.length;
    while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) { endA--; endB--; }
    var ops = [];
    function push(type, text) {
      if (!text) { return; }
      var last = ops[ops.length - 1];
      if (last && last.type === type) { last.text += text; } else { ops.push({ type: type, text: text }); }
    }
    if (start > 0) { push('same', a.slice(0, start).join('')); }
    var midA = a.slice(start, endA), midB = b.slice(start, endB);
    var n = midA.length, m = midB.length;
    if (!n) {
      if (m) { push('add', midB.join('')); }
    } else if (!m) {
      push('del', midA.join(''));
    } else if (n * m > 4000000) {
      // 异常超长文本兜底：整段标记，避免 DP 占用过多内存。
      push('del', midA.join(''));
      push('add', midB.join(''));
    } else {
      var dp = new Array(n + 1);
      for (var i = 0; i <= n; i++) { dp[i] = new Uint16Array(m + 1); }
      for (var i2 = n - 1; i2 >= 0; i2--) {
        for (var j = m - 1; j >= 0; j--) {
          dp[i2][j] = midA[i2] === midB[j] ? dp[i2 + 1][j + 1] + 1 : Math.max(dp[i2 + 1][j], dp[i2][j + 1]);
        }
      }
      var x = 0, y = 0;
      while (x < n && y < m) {
        if (midA[x] === midB[y]) { push('same', midA[x]); x++; y++; }
        else if (dp[x + 1][y] >= dp[x][y + 1]) { push('del', midA[x]); x++; }
        else { push('add', midB[y]); y++; }
      }
      while (x < n) { push('del', midA[x]); x++; }
      while (y < m) { push('add', midB[y]); y++; }
    }
    if (endA < a.length) { push('same', a.slice(endA).join('')); }
    var added = 0, deleted = 0;
    ops.forEach(function (op) {
      var len = Array.from(op.text).length;
      if (op.type === 'add') { added += len; }
      else if (op.type === 'del') { deleted += len; }
    });
    return { ops: ops, added: added, deleted: deleted };
  }

  /** 本次列只展示“相同 + 新增”，上次列只展示“相同 + 删除”；所有文本先转义再包标签。 */
  function diffHtml(ops, side) {
    return ops.map(function (op) {
      if (side === 'current') {
        if (op.type === 'del') { return ''; }
        if (op.type === 'add') { return '<ins class="diff-add">' + esc(op.text) + '</ins>'; }
        return esc(op.text);
      }
      if (op.type === 'add') { return ''; }
      if (op.type === 'del') { return '<del class="diff-del">' + esc(op.text) + '</del>'; }
      return esc(op.text);
    }).join('');
  }

  function versionNumber(v, fallback) {
    var n = Number(v && v.version);
    return isFinite(n) && n > 0 ? Math.floor(n) : fallback;
  }

  function rectifyStateBadge(v) {
    if (v && v.accepted) { return '<span class="badge compare-state" style="color:var(--ok)">已验收通过</span>'; }
    if (v && (v.rejected_reason || v.rejected_at)) { return '<span class="badge compare-state" style="color:var(--high)">已驳回</span>'; }
    return '<span class="badge compare-state" style="color:var(--warn)">待验收</span>';
  }

  function comparePhotos(images, label) {
    return renderPhotos(images, label + '整改照片', 'compare-photos') || '<div class="muted small compare-empty">未留存照片</div>';
  }

  /** 审核对比卡：左本次提交、右所选上次提交（默认紧邻上一次），文字字符级差异 + 照片并排。 */
  function rectifyCompareCard(d, h) {
    var history = (d && Array.isArray(d.rectify_history)) ? d.rectify_history : [];
    if (history.length < 2) { return ''; }
    var lastPrev = history.length - 2;
    var current = history[history.length - 1] || {};
    var prevIdx = view.diffPrev;
    if (typeof prevIdx !== 'number' || isNaN(prevIdx) || Math.floor(prevIdx) !== prevIdx || prevIdx < 0 || prevIdx > lastPrev) { prevIdx = lastPrev; }
    var prev = history[prevIdx] || {};
    var curNote = String(current.note == null ? '' : current.note);
    var prevNote = String(prev.note == null ? '' : prev.note);
    if (!curNote.trim()) { curNote = ''; }
    if (!prevNote.trim()) { prevNote = ''; }
    var diff = diffChars(prevNote, curNote);
    var curNo = versionNumber(current, history.length);
    var prevNo = versionNumber(prev, prevIdx + 1);
    var options = history.slice(0, lastPrev + 1).map(function (v, i) {
      var no = versionNumber(v, i + 1);
      var state = v && v.accepted ? '已通过' : ((v && (v.rejected_reason || v.rejected_at)) ? '已驳回' : '待验收');
      return '<option value="' + i + '"' + (i === prevIdx ? ' selected' : '') + '>第 ' + no + ' 次 · ' + esc(D.fmtTime(v && v.submitted_at)) + ' · ' + state + '</option>';
    }).join('');
    var curNoteHtml = curNote ? diffHtml(diff.ops, 'current') : '<span class="muted">未填写整改说明</span>';
    var prevNoteHtml = prevNote ? diffHtml(diff.ops, 'previous') : '<span class="muted">未填写整改说明</span>';
    var rejectHtml = '';
    if (prev.rejected_reason || prev.rejected_at) {
      rejectHtml = '<div class="compare-reject">' +
        (prev.rejected_reason ? '<div><b>驳回原因：</b>' + esc(prev.rejected_reason) + '</div>' : '') +
        (prev.rejected_at ? '<div class="small">驳回时间：' + esc(D.fmtTime(prev.rejected_at)) + '</div>' : '') + '</div>';
    }
    var id = Number(h.id) || 0;
    return '<div class="card compare-card" id="rectify-compare" data-current-version="' + curNo + '" data-prev-version="' + prevNo + '">' +
      '<div class="compare-head"><div><h4>整改提交对比</h4><div class="muted small">左列本次提交，右列所选上次提交；高亮文字为两版差异。</div></div>' +
      '<label class="compare-picker"><span class="muted small">对比版本</span><select id="diff-prev" aria-label="选择对比的历史整改版本" onchange="CHAPP.selectCompareVersion(this.value,' + id + ')">' + options + '</select></label></div>' +
      '<div class="compare-summary muted small">文字差异：新增 <b>' + diff.added + '</b> 字 / 删除 <b>' + diff.deleted + '</b> 字</div>' +
      '<div class="compare-grid">' +
      '<section class="compare-side compare-current" data-version="' + curNo + '"><div class="compare-side-head"><h4>本次提交（第 ' + curNo + ' 次）</h4>' + rectifyStateBadge(current) + '</div>' +
      '<div class="muted small">提交时间：' + esc(D.fmtTime(current.submitted_at)) + '</div>' +
      '<div class="compare-note">' + curNoteHtml + '</div>' +
      '<div class="compare-label muted small">整改后照片</div>' + comparePhotos(current.images, '本次') + '</section>' +
      '<section class="compare-side compare-prev" data-version="' + prevNo + '"><div class="compare-side-head"><h4>上次提交（第 ' + prevNo + ' 次）</h4>' + rectifyStateBadge(prev) + '</div>' +
      '<div class="muted small">提交时间：' + esc(D.fmtTime(prev.submitted_at)) + '</div>' + rejectHtml +
      '<div class="compare-note">' + prevNoteHtml + '</div>' +
      '<div class="compare-label muted small">整改后照片</div>' + comparePhotos(prev.images, '上次') + '</section>' +
      '</div></div>';
  }

  /** 切换对比版本：只替换对比卡，保持当前滚动位置与“更多信息”展开状态。 */
  function selectCompareVersion(index, id) {
    var d = view.detail;
    var h = d && d.hazard;
    var targetId = Number(id);
    if (!d || !h || (isFinite(targetId) && targetId !== Number(h.id))) {
      if (isFinite(targetId) && targetId) { return openDetail(targetId); }
      return;
    }
    var history = Array.isArray(d.rectify_history) ? d.rectify_history : [];
    var idx = parseInt(index, 10);
    if (isNaN(idx) || idx < 0 || idx > history.length - 2) { idx = Math.max(0, history.length - 2); }
    view.diffPrev = idx;
    var card = q('#detail .compare-card');
    if (card) { card.outerHTML = rectifyCompareCard(d, h); } else { renderDetail(d); }
  }

  function reporterProgressCard(events) {
    var body = events.length
      ? '<ol class="rep-progress">' + events.map(function (t, i) {
          return '<li' + (i === 0 ? ' class="current"' : '') + '><span>' + esc(reporterProgressLabel(t.action)) + '</span><time>' + esc(D.fmtTime(t.created_at)) + '</time></li>';
        }).join('') + '</ol>'
      : '<div class="muted small">暂无进度更新</div>';
    return '<div class="card"><h4>处理进度</h4>' + body + '</div>';
  }

  function reporterCommentCard(d, h) {
    var comments = reporterCommentEvents(d, h);
    if (!reporterShowCommunication(d, h)) { return ''; }
    var canComment = reporterCanComment(h);
    var heading = canComment ? '补充说明' : '沟通记录';
    var empty = canComment ? '暂无补充说明' : '暂无沟通记录';
    var rows = comments.map(function (t) {
      return '<div class="rep-comment"><div class="rep-comment-head"><span>' + (t.actor_id === S.userId ? '我' : '回复') + '</span><time>' + esc(D.fmtTime(t.created_at)) + '</time></div><div>' + esc(t.content) + '</div></div>';
    }).join('');
    var form = canComment
      ? '<div class="rep-comment-form"><label class="field"><span>补充说明</span><textarea id="c-text" maxlength="200" placeholder="输入补充说明"></textarea></label><button class="btn primary" onclick="CHAPP.addComment(' + h.id + ')">发送</button></div>'
      : '';
    return '<details class="card rep-fold"' + (view.reporterCommentsOpen ? ' open' : '') + ' ontoggle="CHAPP.toggleRepComments(this.open)">' +
      '<summary><span>' + heading + '</span>' + (comments.length ? '<span class="muted small">' + comments.length + ' 条</span>' : '') + '</summary>' +
      '<div class="rep-comments">' + (rows || '<div class="muted small">' + empty + '</div>') + '</div>' + form + '</details>';
  }

  function renderReporterDetail(d) {
    var target = q('#detail');
    target.classList.remove('reviewer-detail');
    target.classList.add('reporter-detail');
    var h = d.hazard;
    var own = h.reporter_id === S.userId;
    var progress = reporterProgressEvents(d, h);
    if (!own) {
      // 进入他人的合并主事件：只给状态和处理进度，不展示对方原文、照片、评论或操作。
      target.innerHTML = '<section><div class="card rep-summary"><div class="row"><h3>主事件状态</h3><div class="spacer"></div>' + reporterBadge(h.status) + '</div></div>' +
        reporterProgressCard(progress) + '</section>';
      return;
    }
    var reason = reporterReturnReason(d);
    var title = reporterTitle(h);
    var description = String(h.description || '').trim();
    var html = '<div class="card rep-summary">' +
      '<div class="row wrap"><span class="tag" style="background:var(--primary-soft);color:var(--primary)">' + esc(h.code) + '</span>' + reporterBadge(h.status) +
      '<div class="spacer"></div><time class="muted small">' + esc(D.fmtTime(h.created_at)) + '</time></div>' +
      '<h3 class="rep-title">' + esc(title) + '</h3>' +
      (description && description !== title ? '<p class="rep-desc">' + esc(description) + '</p>' : '') +
      '<div class="muted small">' + esc(h.building_name || '') + (h.location_detail ? ' · ' + esc(h.location_detail) : '') + '</div>' +
      (reason ? '<div class="banner warn rep-reason">退回原因：' + esc(reason) + '</div>' : '') +
      '</div>';
    var photos = (d.images || []).filter(function (im) { return im.hazard_id === h.id && im.kind === 'before'; });
    if (photos.length) { html += '<div class="card"><h4>现场照片</h4>' + renderPhotos(photos) + '</div>'; }
    var afterPhotos = (d.images || []).filter(function (im) { return im.hazard_id === h.id && im.kind === 'after'; });
    if (h.status === 'closed' && afterPhotos.length) {
      html += '<div class="card"><h4>处理结果</h4><div class="muted small">整改后</div>' + renderPhotos(afterPhotos) + '</div>';
    }
    if (d.ai_result && d.ai_result.temp_guide && (h.status === 'pending' || h.status === 'dispatched')) {
      html += '<div class="card rep-guide"><h4>' + esc(d.ai_result.temp_guide.title || '安全提示') + '</h4><ul class="ticks">' + (d.ai_result.temp_guide.items || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul><div class="muted small">' + esc(d.ai_result.temp_guide.note || '') + '</div></div>';
    }
    if (h.merged_into_id) {
      html += '<div class="card"><button class="btn primary block" onclick="CHAPP.openDetail(' + h.merged_into_id + ')">查看主事件进度</button></div>';
    }
    html += reporterProgressCard(progress);
    var actions = [];
    if (withdrawable(h)) { actions.push(['撤回', 'danger', 'CHAPP.openWithdraw(' + h.id + ')']); }
    if (h.status === 'returned') { actions.push(['重新上报', 'primary', 'CHAPP.prepareResubmit(' + h.id + ')']); }
    if (actions.length) {
      html += '<div class="card"><div class="row wrap gap rep-actions">' + actions.map(function (b) { return '<button class="btn ' + b[1] + '" onclick="' + b[2] + '">' + b[0] + '</button>'; }).join('') + '</div></div>';
    }
    var blocked = withdrawBlockedReason(h);
    if (blocked) { html += '<div class="card"><p class="own-lock small">' + esc(blocked) + '</p></div>'; }
    html += reporterCommentCard(d, h);
    target.innerHTML = '<section>' + html + '</section>';
  }

  // 预览只读取当前组已展示的照片，不另外请求详情或遍历其他角色/版本的图片。
  function photoThumb(src, label) {
    return `<button type="button" class="photo-thumb" aria-haspopup="dialog" aria-label="放大查看${esc(label)}" title="点击放大"
      onkeydown="event.stopPropagation()" onclick="event.stopPropagation();CHAPP.previewPhoto(this)"><img src="${esc(src)}" alt="${esc(label)}" loading="lazy"></button>`;
  }
  function renderPhotos(images, label, group = 'photos') {
    const list = Array.isArray(images) ? images.filter(im => im && im.file_path) : [];
    if (!list.length) return '';
    return `<div class="${group}">` + list.map((im, i) => {
      const name = label || (im.kind === 'after' ? '整改后照片' : '现场照片');
      return photoThumb(API.assetUrl(im.file_path), name + ' ' + (i + 1));
    }).join('') + '</div>';
  }

  // 在同一 WebView 中使用原生模态层，保留底下的整改弹窗、输入、焦点和滚动位置。
  function previewPhoto(trigger) {
    if (q('#photo-viewer[open]')) return;
    const group = trigger.closest('.photos,.compare-photos') || trigger;
    const images = Array.from(group.querySelectorAll('.photo-thumb img'));
    const source = trigger.querySelector('img');
    let index = images.indexOf(source);
    if (index < 0) return;
    const dialog = document.createElement('dialog');
    dialog.id = 'photo-viewer';
    dialog.setAttribute('aria-label', '照片预览');
    dialog.innerHTML = `<div class="photo-bar"><span aria-live="polite"></span>
      <button type="button" class="photo-close" aria-label="关闭照片预览" title="关闭 (Esc)" autofocus>×</button></div>
      <div class="photo-stage"><img alt="" draggable="false"><p role="status"></p></div>
      <div class="photo-tools">
        <button type="button" class="photo-prev" aria-label="上一张">‹</button>
        <button type="button" class="photo-zoom">放大</button>
        <button type="button" class="photo-next" aria-label="下一张">›</button>
      </div>`;
    const stage = dialog.querySelector('.photo-stage');
    const image = stage.querySelector('img');
    const status = stage.querySelector('p');
    const zoom = dialog.querySelector('.photo-zoom');
    const prev = dialog.querySelector('.photo-prev');
    const next = dialog.querySelector('.photo-next');
    prev.hidden = next.hidden = images.length === 1;
    function fit(enlarged) {
      stage.classList.toggle('enlarged', enlarged);
      zoom.textContent = enlarged ? '适应窗口' : '放大';
      stage.scrollLeft = (stage.scrollWidth - stage.clientWidth) / 2;
      stage.scrollTop = (stage.scrollHeight - stage.clientHeight) / 2;
    }
    function show(step) {
      index = (index + step + images.length) % images.length;
      const thumb = images[index];
      dialog.querySelector('.photo-bar span').textContent = thumb.alt + (images.length > 1 ? `  ·  ${index + 1} / ${images.length}` : '');
      fit(false);
      status.textContent = '加载中…';
      zoom.disabled = image.hidden = true;
      image.alt = thumb.alt;
      image.src = thumb.src;
    }
    image.onload = () => {
      status.textContent = '';
      image.style.setProperty('--ratio', image.naturalWidth / image.naturalHeight);
      zoom.disabled = image.hidden = false;
    };
    image.onerror = () => { status.textContent = '照片加载失败，请检查网络或图片文件'; };
    image.onclick = zoom.onclick = () => fit(!stage.classList.contains('enlarged'));
    prev.onclick = () => show(-1);
    next.onclick = () => show(1);
    dialog.querySelector('.photo-close').onclick = () => dialog.close();
    dialog.onclick = e => { if (!e.target.closest('button,img')) dialog.close(); };
    dialog.onkeydown = e => {
      if (images.length > 1 && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
        e.preventDefault();
        show(e.key === 'ArrowLeft' ? -1 : 1);
      }
    };
    dialog.onclose = () => dialog.remove();
    document.body.appendChild(dialog);
    dialog.showModal();
    show(0);
  }

  // 本地 Blob 地址在缩略图加载后仍供大图复用；换图、关闭表单、导航时才释放。
  function disposePhotos(root) {
    q('#photo-viewer[open]')?.close();
    root.querySelectorAll('.photo-selection img[src^="blob:"]').forEach(img => URL.revokeObjectURL(img.src));
  }
  function bindPhotoInput(input, preview) {
    input.onchange = () => {
      disposePhotos(preview);
      preview.replaceChildren();
      const files = Array.from(input.files);
      if (files.length > 3 || files.some(f => f.size > 8 * 1024 * 1024)) {
        input.value = '';
        return toast('最多选择 3 张照片，每张不超过 8 MB');
      }
      files.forEach((file, i) => {
        const tile = document.createElement('div');
        tile.className = 'photo-selection';
        tile.innerHTML = photoThumb(URL.createObjectURL(file), file.name) +
          `<button type="button" class="photo-remove" aria-label="移除照片 ${i + 1}" title="移除照片">×</button>`;
        tile.querySelector('.photo-remove').onclick = () => {
          const remaining = new DataTransfer();
          files.forEach((item, j) => { if (j !== i) remaining.items.add(item); });
          input.files = remaining.files;
          input.onchange();
        };
        preview.appendChild(tile);
      });
    };
  }

  function aiCard(ai) {
    var h = '<div class="card ai-card"><h4>AI 处置决策</h4>';
    if (ai.risk) { h += '<div class="ai-risk"><strong>' + esc(ai.risk.level_label) + ' · ' + esc(ai.risk.score) + ' 分</strong><div class="small muted">影响范围：' + esc(ai.risk.impact) + '</div>' + (ai.risk.basis && ai.risk.basis.length ? '<ul class="ticks">' + ai.risk.basis.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' : '') + '</div>'; }
    if (ai.plan && ai.plan.steps && ai.plan.steps.length) {
      h += '<h4>推荐处置方案</h4>' + ai.plan.steps.map(function (s) { return '<div class="step"><div>' + s.order + '. ' + esc(s.action) + '</div><div class="s-meta">' + esc(s.owner_role) + ' · ' + esc(s.eta_hours) + 'h · 交付：' + esc(s.deliverable) + '</div></div>'; }).join('');
      if (ai.plan.accept_points && ai.plan.accept_points.length) { h += '<div class="small muted">验收要点：' + ai.plan.accept_points.map(esc).join('；') + '</div>'; }
    }
    if (ai.advice) {
      var groups = [['现场管控', ai.advice.immediate], ['人员防护', ai.advice.protection], ['临时措施', ai.advice.interim], ['长期整改', ai.advice.longterm]];
      h += '<h4>处置建议</h4>'; groups.forEach(function (g) { if (g[1] && g[1].length) { h += '<div class="small" style="font-weight:600;margin-top:6px">' + g[0] + '</div><ul class="ticks">' + g[1].map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>'; } });
    }
    if (ai.recommendation) { var r = ai.recommendation; h += '<h4>建议分配</h4><div class="small">责任部门：' + esc(r.department || '待定') + ' · 建议处置人：' + esc(r.assignee_name || '暂无（人工派单）') + ' · 建议时限：' + esc(r.deadline_hours) + 'h</div><div class="small muted">' + esc(r.rationale || '') + '</div>'; }
    return h + '</div>';
  }

  /** 有 can_set_priority 权限时提供设置控件，否则只显示徽标。 */
  function priorityEditor(h) {
    var p = CH.perm.of(S.user);
    if (!p.can_set_priority) { return ''; }
    var cur = h.priority || 'normal';
    var opts = Object.keys(D.PRIORITIES).map(function (k) {
      return '<option value="' + k + '"' + (cur === k ? ' selected' : '') + '>' + esc(D.priorityLabel(k)) + '</option>';
    }).join('');
    return '<div class="prio-row"><span class="muted small">调整优先级</span>' +
      '<select class="prio-select" id="prio-select" aria-label="调整事件优先级" title="调整事件优先级" onchange="CHAPP.confirmPriority(' + h.id + ', this.value)">' + opts + '</select>' +
      '<span class="muted small">修改后立即生效并记录时间轴</span></div>';
  }

  function actionsRow(h, d, opts) {
    opts = opts || {};
    // 上报人视图的撤回/重提在 renderReporterDetail 内单独处理；其他角色在本行显示本人单的撤回。
    var uid = S.userId, btns = [];
    var notes = [];
    // 权限口径见 web/perm.js：优先 permissions，缺失时回退 role/flags。
    var p = CH.perm.of(S.user);
    if (h.status === 'dispatched' && h.assignee_id === uid) { btns.push(['接单', 'primary', 'CHAPP.doAccept(' + h.id + ')']); }
    if (h.status === 'processing' && h.assignee_id === uid) { btns.push(['提交整改', 'primary', 'CHAPP.openRectify(' + h.id + ')']); }
    // 验收前须检查本人上报回避条件。
    if (h.status === 'reviewing' && p.can_verify) {
      var verifyLock = ownLock(h, 'verify');
      if (verifyLock) { notes.push(verifyLock); }
      else { btns.push(['验收通过', 'primary', 'CHAPP.doReview(' + h.id + ',\'pass\')']); btns.push(['驳回', 'danger', 'CHAPP.openReject(' + h.id + ')']); }
    }
    // 待派单和已派未接状态才可人工派单或退回补充。
    if (p.can_dispatch && (h.status === 'pending' || h.status === 'dispatched')) {
      btns.push(['人工派单', 'ghost', 'CHAPP.openDispatch(' + h.id + ')']);
      var returnLock = ownLock(h, 'return');
      if (returnLock) { notes.push(returnLock); }
      else { btns.push(['退回补充', 'danger', 'CHAPP.openReturn(' + h.id + ')']); }
    }
    if (h.status === 'returned' && Number(h.reporter_id) === Number(S.userId)) { btns.push(['重新上报', 'primary', 'CHAPP.prepareResubmit(' + h.id + ')']); }
    if (withdrawable(h)) { btns.push(['撤回', 'danger', 'CHAPP.openWithdraw(' + h.id + ')']); }
    // 发起人工复核：非纯复核员均可（处置人 / 主管 / 管理员）；纯复核员不显示。
    if (!opts.omitReviewRequest && canRequestReviewNow(h, d)) {
      btns.push(['申请复核', 'ghost', 'CHAPP.openReviewRequest(' + h.id + ')']);
    }
    var blocked = withdrawBlockedReason(h);
    if (blocked) { notes.push(blocked); }
    if (!btns.length && !notes.length) { return ''; }
    return '<div class="card">' +
      (btns.length ? '<div class="row wrap gap">' + btns.map(function (b) { return '<button class="btn ' + b[1] + '" onclick="' + b[2] + '">' + b[0] + '</button>'; }).join('') + '</div>' : '') +
      notes.map(function (n) { return '<p class="own-lock small">' + esc(n) + '</p>'; }).join('') + '</div>';
  }

  // ---------------- 动作 ----------------
  async function doAccept(id) { try { await API.accept(id, S.userId); toast('已接单'); openDetail(id); } catch (e) { toast(e.message); } }
  async function doReview(id, decision) { try { await API.review(id, S.userId, decision, ''); toast(decision === 'pass' ? '已通过归档' : '已驳回'); openDetail(id); } catch (e) { toast(e.message); } }

  async function confirmPriority(id, priority) {
    try {
      await API.setPriority(id, { operator_id: S.userId, priority: priority, remark: '' });
      toast('优先级已更新');
      openDetail(id);
    } catch (e) {
      toast(e.message);
      openDetail(id);
    }
  }

  function openReject(id) {
    modal('驳回整改', '<label class="field"><span>驳回原因 *</span><textarea id="rj" maxlength="200" placeholder="请填写驳回原因"></textarea></label>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button><button class="btn danger" onclick="CHAPP.confirmReject(' + id + ')">确认驳回</button>');
  }
  async function confirmReject(id) { var r = (q('#rj').value || '').trim(); if (!r) { return toast('请填写驳回原因'); } try { await API.review(id, S.userId, 'reject', r); toast('已驳回'); closeModal(); openDetail(id); } catch (e) { toast(e.message); } }

  // ---------------- 人工复核 ----------------
  function openReviewRequest(id) {
    modal('申请人工复核', '<p class="muted small">对 AI 研判 / 处置建议有疑问时，可提交人工复核，由复核人处理。</p>' +
      '<label class="field"><span>复核原因</span><textarea id="rq-reason" maxlength="200" placeholder="请说明疑问点（选填）"></textarea></label>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button><button class="btn primary" onclick="CHAPP.confirmReviewRequest(' + id + ')">提交复核</button>');
  }
  async function confirmReviewRequest(id) {
    var reason = ((q('#rq-reason') && q('#rq-reason').value) || '').trim();
    try {
      await API.reviewRequest(id, S.userId, reason);
      toast('已提交人工复核，可在“我的复核”查看或撤回申请');
      closeModal();
    } catch (e) { toast(e.message); }
  }
  async function openReviewDecision(id, approve) {
    var item = CH.admin.state.reviews.find(r => r.id === id);
    var target = q('#view');
    if (!target || view.tab !== 'reviews' || !item || item.status !== 'pending') { return toast('复核记录已更新，请刷新复核队列'); }
    // 旧服务的队列不含上报人字段，决策前先从详情确认，不能据此放行自审。
    if (item.hazard_reporter_id == null) {
      try {
        var d = await API.detail(item.hazard_id);
        if (!target.isConnected) { return; }
        if (!d.hazard || !d.hazard.reporter_id) { return toast('无法确认上报人，暂时不能复核'); }
        item.hazard_reporter_id = d.hazard.reporter_id;
      } catch (e) { if (target.isConnected) { toast('核对上报人失败：' + e.message); } return; }
    }
    var lock = CH.admin.reviewSelfNote(item);
    if (lock) { return toast(lock); }
    modal(approve ? '复核通过' : '复核驳回',
      '<p class="muted small">' + (approve ? '确认通过该复核申请？' : '确认驳回该复核申请？') + '</p>' +
      '<label class="field"><span>' + (approve ? '复核意见（选填）' : '驳回说明（选填）') + '</span><textarea id="rv-note" maxlength="200" placeholder="输入复核意见"></textarea></label>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button><button class="btn ' + (approve ? 'primary' : 'danger') + '" onclick="CHAPP.confirmReviewDecision(' + id + ',' + (approve ? 'true' : 'false') + ')">' + (approve ? '确认通过' : '确认驳回') + '</button>');
  }
  async function confirmReviewDecision(id, approve) {
    var note = ((q('#rv-note') && q('#rv-note').value) || '').trim();
    try {
      await API.decideReview(id, { decider_id: S.userId, approve: !!approve, note: note });
      toast(approve ? '复核已通过' : '复核已驳回');
      closeModal();
      if (CH.admin && CH.admin.refreshReviews) { CH.admin.refreshReviews(); }
    } catch (e) { toast(e.message); }
  }

  function openReturn(id) {
    modal('退回补充', '<p class="muted small">退回后该事件进入“已退回”，仅上报人可见并可重新上报。</p><label class="field"><span>退回原因 *</span><textarea id="rt" maxlength="200" placeholder="请说明需要补充/修改的内容"></textarea></label>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button><button class="btn danger" onclick="CHAPP.confirmReturn(' + id + ')">确认退回</button>');
  }
  async function confirmReturn(id) { var r = (q('#rt').value || '').trim(); if (!r) { return toast('请填写退回原因'); } try { await API.returnHazard(id, S.userId, r); toast('已退回'); closeModal(); go(S.user.role === 'admin' ? (isAdminTab(view.tab) ? view.tab : 'list') : 'all'); } catch (e) { toast(e.message); } }

  function openWithdraw(id) {
    var h = view.detail && view.detail.hazard;
    if (!h || Number(h.id) !== Number(id) || !withdrawable(h)) { return toast(withdrawBlockedReason(h) || '当前上报不能撤回，请刷新后重试'); }
    modal('撤回上报', '<p class="muted small">撤回后该上报从活动列表移除，无法恢复。保留到本机草稿箱可带原文和位置重新提交（照片需重选）。</p>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button><button class="btn" onclick="CHAPP.confirmWithdraw(' + id + ',false)">不保留</button><button class="btn primary" onclick="CHAPP.confirmWithdraw(' + id + ',true)">保留到草稿箱</button>');
  }
  async function confirmWithdraw(id, keep) {
    var d = view.detail, h = d ? d.hazard : null;
    if (!h || Number(h.id) !== Number(id) || !withdrawable(h)) { return toast(withdrawBlockedReason(h) || '当前上报不能撤回，请刷新后重试'); }
    var user = S.user, dialog = q('.modal-mask');
    if (!dialog || dialog.dataset.busy) { return; }
    dialog.dataset.busy = '1';
    try {
      await API.withdraw(id, S.userId);
      if (S.user !== user) { return; }
      var saved = keep && saveDraft({ description: h.description, buildingId: h.building_id, buildingName: h.building_name, location: h.location_detail, savedAt: Date.now() });
      if (!dialog.isConnected) { return; }
      toast(!keep ? '已撤回' : saved ? '已撤回并存入草稿箱' : '已撤回，但本机未能保存草稿，已回填上报表单');
      closeModal();
      if (keep && !saved) {
        view.prefill = { description: h.description, buildingId: h.building_id, location: h.location_detail };
        view.tab = 'report'; renderShell();
      } else { go('my'); }
    } catch (e) {
      if (dialog.isConnected) { delete dialog.dataset.busy; toast('撤回失败：' + e.message); }
    }
  }

  function prepareResubmit(id) {
    var d = view.detail;
    if (!d || !d.hazard || Number(d.hazard.id) !== Number(id)) { return; }
    var h = d.hazard, reason = reporterReturnReason(d);
    if (h.reporter_id !== S.userId || h.status !== 'returned') { return toast('仅可重新提交本人已退回的上报'); }
    view.prefill = { resubmitId: id, description: h.description, buildingId: h.building_id, location: h.location_detail, reason: reason };
    view.tab = 'report'; view.filter = 'all'; renderShell();
  }

  function openRectify(id) {
    var d = view.detail, lr = d && d.last_rectify;
    var noteVal = lr && lr.exist ? lr.note : '';
    var banner = (lr && lr.exist) ? '<div class="banner warn">上次整改被驳回：' + esc(lr.reject_reason || '') + '</div>' : '';
    var photoHint = (lr && lr.exist && lr.images && lr.images.length) ? '<div id="rf-previous" class="small muted">上次提交了 ' + lr.images.length + ' 张整改后照片（可不选新图直接重提）' + renderPhotos(lr.images, '上次整改照片') + '</div>' : '';
    modal('提交整改', banner +
      '<label class="field"><span>整改说明 *</span><textarea id="rf-note" maxlength="200">' + esc(noteVal) + '</textarea></label>' +
      '<label class="field"><span>整改后照片（1–3张，点击照片可放大）</span><input class="input" type="file" id="rf-files" accept="image/*" multiple /></label><div class="photos" id="rf-preview"></div>' + photoHint +
      '<div id="rfg" class="small muted" style="margin-top:6px">加载建议…</div>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button><button class="btn primary" onclick="CHAPP.submitRectify(' + id + ')">提交整改</button>');
    bindPhotoInput(q('#rf-files'), q('#rf-preview'));
    loadRectifyGuidance(id);
  }

  async function loadRectifyGuidance(id) {
    var box = q('#rfg'); if (!box) { return; }
    try {
      var g = await API.guidance(id, 'rectify', false);
      var html = '<div style="font-weight:600;margin-bottom:4px">完善建议 <span class="muted">[' + (g.source === 'model' ? 'AI' : '规则建议') + ']</span> <a href="javascript:void(0)" onclick="CHAPP.modelGuidance(' + id + ')">用模型生成</a></div>';
      html += '<ul class="ticks">' + (g.suggestions || []).map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('') + '</ul>';
      if (g.checklist && g.checklist.length) { html += '<div style="font-weight:600;margin:6px 0 2px">整改要点清单</div>' + g.checklist.map(function (c, i) { return '<div class="checkitem" onclick="this.classList.toggle(\'done\')"><span class="txt">' + esc(c) + '</span></div>'; }).join(''); }
      box.innerHTML = html;
    } catch (e) { box.textContent = '建议加载失败（可正常提交）'; }
  }
  async function modelGuidance(id) {
    var box = q('#rfg'); if (box) { box.innerHTML = '正在请求模型…'; }
    try { var g = await API.guidance(id, 'rectify', true); renderGuidanceInto(g); toast(g.source === 'model' ? '已生成' : '模型不可用，保留规则建议'); }
    catch (e) { toast('模型生成失败，已保留规则建议'); loadRectifyGuidance(id); }
  }
  function renderGuidanceInto(g) {
    var box = q('#rfg'); if (!box) { return; }
    var html = '<div style="font-weight:600;margin-bottom:4px">完善建议 <span class="muted">[' + (g.source === 'model' ? 'AI' : '规则建议') + ']</span></div><ul class="ticks">' + (g.suggestions || []).map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('') + '</ul>';
    box.innerHTML = html;
  }

  async function submitRectify(id) {
    var note = (q('#rf-note').value || '').trim(); if (!note) { return toast('请填写整改说明'); }
    try {
      var fd = new FormData(); fd.append('note', note); fd.append('operator_id', String(S.userId));
      var fi = q('#rf-files'); if (fi && fi.files) { for (var i = 0; i < fi.files.length; i++) { fd.append('after_images', fi.files[i]); } }
      await API.submitRectify(id, fd); toast('已提交，等待验收'); closeModal(); openDetail(id);
    } catch (e) { toast(e.message); }
  }

  async function openDispatch(id) {
    var agents = view.users.filter(function (u) { return u.role === 'agent'; });
    if (!agents.length) {
      try { view.users = (await API.listUsers()) || []; } catch (e) { return toast(e.message); }
      agents = view.users.filter(function (u) { return u.role === 'agent'; });
    }
    var opts = agents.map(function (a) { return '<option value="' + a.id + '">' + esc(a.name) + ' · ' + esc(a.dept) + '</option>'; }).join('');
    modal('人工派单', '<label class="field"><span>处置人</span><select id="dp-agent">' + opts + '</select></label>' +
      '<label class="field"><span>处置时限（1–720 小时）</span><input class="input" id="dp-hours" type="number" value="24" min="1" max="720" /></label>' +
      '<label class="field"><span>备注</span><textarea id="dp-remark" maxlength="200"></textarea></label>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button><button class="btn primary" onclick="CHAPP.confirmDispatch(' + id + ')">确认派单</button>');
  }
  async function confirmDispatch(id) {
    var aid = parseInt(q('#dp-agent').value, 10), hours = parseInt(q('#dp-hours').value, 10), remark = (q('#dp-remark').value || '').trim();
    var dept = ''; view.users.forEach(function (u) { if (u.id === aid) { dept = u.dept; } });
    try { await API.dispatch(id, { operator_id: S.userId, assignee_id: aid, department: dept, deadline_hours: hours, remark: remark }); toast('已派单'); closeModal(); openDetail(id); }
    catch (e) { toast(e.message); }
  }

  async function addComment(id) {
    var t = (q('#c-text').value || '').trim(); if (!t) { return toast('请输入补充说明'); }
    try {
      await API.comment(id, S.userId, t); toast('已发送');
      if (S.user.role === 'reporter') { view.reporterCommentsOpen = true; }
      openDetail(id);
    } catch (e) { toast(e.message); }
  }

  // ---------------- 消息 ----------------
  // 快速返回时等写入结束再查本人消息，不缓存事件级已读标记，以免吞掉后续新通知。
  async function currentNotifications(target) {
    await Promise.allSettled(pendingReads);
    if (!target.isConnected) return [];
    return API.notifications(S.userId);
  }

  async function markDetailRead(d) {
    const uid = S.userId, token = S.token, id = d.hazard.id;
    try {
      await API.readHazardNotifications(id);
      return;
    } catch (e) {
      // 旧版静态根路由可能把未知 POST 返回为 405；业务错误不回退。
      if (![404, 405].includes(e.status) || (e.code && e.code !== e.status * 100)) throw e;
    }
    if (token !== S.token) return;
    const notices = await API.notifications(uid);
    if (token !== S.token) return;
    const ids = new Set([id]);
    for (const event of d.timeline || []) {
      if (event.action !== 'merged' || !event.payload_json) continue;
      try {
        const child = JSON.parse(event.payload_json).merged_hazard_id;
        if (child) ids.add(child);
      } catch (e) { /* 未记录子事件编号时不推测关联 */ }
    }
    const results = await Promise.allSettled(notices
      .filter(n => n.user_id === uid && !n.is_read && ids.has(n.hazard_id))
      .map(n => API.readNotification(uid, n.id)));
    const failed = results.find(r => r.status === 'rejected');
    if (failed) throw failed.reason;
  }

  async function renderMessages() {
    var v = q('#view'); v.innerHTML = '<div class="empty">加载中…</div>';
    try {
      var list = await currentNotifications(v);
      if (!v.isConnected) return;
      if (!list.length) { v.innerHTML = '<div class="empty">暂无消息</div>'; return; }
      const unread = list.filter(n => !n.is_read).length;
      v.innerHTML = `<div class="tabs"><button class="chip active">全部 ${list.length}</button><button class="chip">未读 ${unread}</button></div><div class="list">` + list.map(n =>
        `<button class="notice ${n.is_read ? 'read' : 'unread'}" onclick="CHAPP.openDetail(${n.hazard_id})">
          <span>${D.notifyLabel(n.type)}</span><span>${esc(n.content)}</span><time>${D.fmtTime(n.created_at)}</time></button>`
      ).join('') + '<div class="empty hidden">暂无未读消息</div></div>';
      const filters = v.querySelectorAll('.chip');
      filters.forEach((button, i) => button.onclick = () => {
        filters.forEach(b => b.classList.toggle('active', b === button));
        v.querySelectorAll('.read').forEach(row => row.classList.toggle('hidden', i === 1));
        v.querySelector('.empty').classList.toggle('hidden', i === 0 || unread > 0);
      });
    } catch (e) { v.innerHTML = '<div class="banner warn">加载失败：' + esc(e.message) + '</div>'; }
  }

  // ---------------- 草稿箱（本机） ----------------
  function getDrafts() {
    try {
      var arr = JSON.parse(localStorage.getItem(DRAFT_KEY(S.userId)) || '[]');
      return Array.isArray(arr) ? arr.filter(d => d && typeof d.description === 'string') : [];
    } catch (e) { return []; }
  }
  function setDrafts(arr) { try { localStorage.setItem(DRAFT_KEY(S.userId), JSON.stringify(arr)); return true; } catch (e) { return false; } }
  function saveDraft(d) { var arr = getDrafts(); d.id = 'd' + Date.now(); arr.unshift(d); return setDrafts(arr); }
  function renderDrafts() {
    var arr = getDrafts();
    var v = q('#view');
    if (!arr.length) { v.innerHTML = '<div class="empty">草稿箱为空<br/><span class="small">撤回上报时选择“保留”会存入这里</span></div>'; return; }
    v.innerHTML = '<div class="list">' + arr.map(function (d, i) {
      return '<div class="hz-card"><div class="title">' + esc(d.description || '（无描述）') + '</div>' +
        '<div class="meta"><span>' + esc(d.buildingName || '') + (d.location ? ' · ' + esc(d.location) : '') + '</span><span class="muted small">' + D.fmtTime(new Date(d.savedAt).toISOString()) + '</span></div>' +
        '<div class="row gap" style="margin-top:8px"><button class="btn primary small" onclick="CHAPP.resumeDraft(' + i + ')">继续编辑重提</button><button class="btn danger small" onclick="CHAPP.deleteDraft(' + i + ')">删除</button></div></div>';
    }).join('') + '</div>';
  }
  function resumeDraft(i) { var d = getDrafts()[i]; if (!d) { return; } view.prefill = { description: d.description, buildingId: d.buildingId, location: d.location }; view.tab = 'report'; renderShell(); }
  function deleteDraft(i) { var arr = getDrafts(); arr.splice(i, 1); setDrafts(arr); renderDrafts(); }

  // ---------------- 我的复核（撤回待审申请；复核他人申请走独立队列） ----------------
  var MY_REVIEW_STATUS = { pending: '待处理', approved: '已通过', rejected: '已驳回', withdrawn: '已撤回' };
  async function renderMyReviews() {
    var v = q('#view'), seq = (renderMyReviews.seq || 0) + 1;
    renderMyReviews.seq = seq;
    v.innerHTML = '<div class="empty">加载中…</div>';
    try {
      var list = await API.get('/reviews/mine');
      if (!v.isConnected || renderMyReviews.seq !== seq) { return; }
      if (!Array.isArray(list)) { throw new Error('复核列表格式异常，请检查服务版本'); }
      list = list.filter(r => r && Number(r.requested_by) === Number(S.userId));
      if (!list.length) { v.innerHTML = '<div class="empty">暂无复核申请<br><span class="small">在事件详情中申请人工复核后，可在此查看进度</span></div>'; return; }
      v.innerHTML = '<div class="my-reviews">' + list.map(function (r) {
        var st = Object.prototype.hasOwnProperty.call(MY_REVIEW_STATUS, r.status) ? r.status : '';
        var color = st === 'pending' ? 'var(--warn)' : (st === 'approved' ? 'var(--ok)' : (st === 'withdrawn' ? 'var(--text3)' : 'var(--high)'));
        var lock = Number(r.hazard_reporter_id) === Number(S.userId);
        return '<article class="my-review" data-review-id="' + r.id + '">' +
          '<div class="row wrap"><span class="tag" style="background:var(--primary-soft);color:var(--primary)">' + esc(r.hazard_code || ('#' + r.hazard_id)) + '</span>' +
          '<span class="badge" style="color:' + color + '">' + (MY_REVIEW_STATUS[st] || '状态未知') + '</span><div class="spacer"></div><time>' + D.fmtTime(r.created_at) + '</time></div>' +
          '<button class="my-review-title" onclick="CHAPP.openDetail(' + r.hazard_id + ')">' + esc(r.hazard_title || ('事件 ' + r.hazard_id)) + '</button>' +
          '<div class="muted small">复核原因：' + esc(r.reason || '（未填写）') + '</div>' +
          (r.decision_note ? '<div class="muted small">处理意见：' + esc(r.decision_note) + '</div>' : '') +
          (st === 'pending' ? '<div class="row wrap my-review-foot"><span class="small muted">' + (lock ? '本人上报，由其他复核人处理' : '等待复核人处理') + '</span><div class="spacer"></div><button class="btn danger small" onclick="CHAPP.openWithdrawReview(' + r.id + ')">撤回复核申请</button></div>' : '') +
          '</article>';
      }).join('') + '</div>';
    } catch (e) {
      if (!v.isConnected || renderMyReviews.seq !== seq) { return; }
      var message = [404, 405].includes(e.status) ? '当前服务不支持“我的复核”，请升级后端。' : '加载失败：' + e.message;
      v.innerHTML = '<div class="banner warn">' + esc(message) + '</div><button class="btn" onclick="CHAPP.go(\'my-reviews\')">重新加载</button>';
    }
  }
  function openWithdrawReview(id) {
    modal('撤回复核申请', '<p class="muted small">仅本人发起的待处理申请可以撤回。撤回后需重新提交复核申请。</p>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button><button class="btn danger" onclick="CHAPP.confirmWithdrawReview(' + id + ')">确认撤回</button>');
  }
  async function confirmWithdrawReview(id) {
    var dialog = q('.modal-mask');
    if (!dialog || dialog.dataset.busy) { return; }
    dialog.dataset.busy = '1';
    try {
      var result = await API.post('/reviews/' + id + '/withdraw');
      if (!dialog.isConnected) { return; }
      if (!result || result.id !== id || result.status !== 'withdrawn') { throw new Error('撤回结果异常，请刷新后确认'); }
      toast('复核申请已撤回');
      closeModal();
      if (view.tab === 'my-reviews') { return renderMyReviews(); }
      if (view.tab === 'reviews') { CH.admin.refreshReviews(); }
    } catch (e) {
      if (!dialog.isConnected) { return; }
      delete dialog.dataset.busy;
      toast([404, 405].includes(e.status) && e.code !== 40404 ? '当前服务不支持撤回复核申请，请升级后端。' : e.message);
      if (e.status === 409) { closeModal(); route(); }
    }
  }

  // ---------------- 弹层/工具 ----------------
  function modal(title, body, footer) {
    disposePhotos(MODAL);
    MODAL.innerHTML = '<div class="modal-mask" onclick="if(event.target===this)CHAPP.closeModal()"><div class="modal"><h3>' + esc(title) + '</h3>' + body + '<div class="row gap" style="margin-top:14px;justify-content:flex-end">' + (footer || '') + '</div></div></div>';
  }
  function closeModal() { disposePhotos(MODAL); MODAL.innerHTML = ''; }

  function init() {
    if (API.setUnauthorizedHandler) { API.setUnauthorizedHandler(handleUnauthorized); }
    var u = null, token = '', expires = '';
    try {
      u = JSON.parse(localStorage.getItem(STORAGE_USER) || 'null');
      token = localStorage.getItem(STORAGE_TOKEN) || '';
      expires = localStorage.getItem(STORAGE_EXPIRES) || '';
    } catch (e) { u = null; token = ''; }
    if (u && u.id && token) {
      S.user = u; S.userId = u.id; S.token = token; S.expiresAt = expires;
      if (API.setSession) { API.setSession(u, token, expires); }
      API.authMe().then(function (me) {
        saveSession(me, token, expires);
        view.tab = defaultTabForRole(me);
        renderShell();
        syncAssistant(true);
      }).catch(function () {
        clearLocalSession();
        renderLogin('登录已失效，请重新登录');
        syncAssistant(true);
      });
      return;
    }
    clearLocalSession();
    renderLogin('');
    syncAssistant(true);
  }

  window.CHAPP = {
    init: init, submitLogin: submitLogin, fillDemo: fillDemo, logout: logout, go: go, setFilter: setFilter,
    esc: esc, toast: toast,
    openDetail: openDetail, submitReport: submitReport,
    doAccept: doAccept, doReview: doReview, openReject: openReject, confirmReject: confirmReject,
    confirmPriority: confirmPriority,
    openReviewRequest: openReviewRequest, confirmReviewRequest: confirmReviewRequest,
    openReviewDecision: openReviewDecision, confirmReviewDecision: confirmReviewDecision,
    openReturn: openReturn, confirmReturn: confirmReturn, openWithdraw: openWithdraw, confirmWithdraw: confirmWithdraw,
    openWithdrawReview: openWithdrawReview, confirmWithdrawReview: confirmWithdrawReview,
    prepareResubmit: prepareResubmit, openRectify: openRectify, submitRectify: submitRectify, modelGuidance: modelGuidance,
    openDispatch: openDispatch, confirmDispatch: confirmDispatch, addComment: addComment,
    selectCompareVersion: selectCompareVersion, previewPhoto: previewPhoto,
    refreshAfterAssistant: refreshAfterAssistant, onSensorAccessRevoked: onSensorAccessRevoked,
    toggleRepComments: function (open) { view.reporterCommentsOpen = !!open; },
    resumeDraft: resumeDraft, deleteDraft: deleteDraft,
    openModal: modal, closeModal: closeModal
  };

  document.addEventListener('DOMContentLoaded', init);
  if (document.readyState !== 'loading') { init(); }
})();
