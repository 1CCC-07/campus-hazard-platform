/* 账号组管理与操作记录（零构建，挂载 window.CH.org）
 *
 * 账号页：超管看全部账号；管理员（非超管 is_admin）看所有非超管账号并管理主管/复核员/员工；
 *        部门主管只看本部门并可管理本部门普通员工。新增/编辑/停用/重置密码/删除均由后端鉴权，
 *        页面只按 manageable（缺省时按本地权限规则兜底）展示可操作按钮。
 * 操作记录页：超管 / 管理员查看全部账号；部门主管只看本人及本部门员工的记录；
 *        交互上按用户与按事件两种方式互斥，叠加关键词 / 动作类别 / 日期范围。
 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  var API = CH.api;
  var D = CH.dict || {};

  var state = {
    tab: '',
    accounts: {
      seq: 0, status: 'idle', error: '', msg: '',
      users: [], byId: {}, groups: [],
      q: '', roleFilter: 'all', collapsed: {}, busy: {},
      formMode: '', formId: 0, saving: false
    },
    audit: {
      seq: 0, optionsSeq: 0, optionsStatus: 'idle', optionsError: '', options: null,
      mode: 'all', actorId: '', hazardId: '',
      q: '', category: '', dateFrom: '', dateTo: '',
      offset: 0, limit: 20, items: [], total: 0, scope: null,
      status: 'idle', error: '', qTimer: null
    },
    auditSettings: {
      seq: 0, archivesSeq: 0, status: 'idle', error: '', data: null, categories: [],
      notice: null, saving: false, maintaining: false, confirmingMaintenance: false,
      lastMaintenance: null, archivesStatus: 'idle', archivesError: '', archives: []
    }
  };

  var KIND = {
    super: { label: '超级管理员' },
    admin: { label: '管理员' },
    supervisor: { label: '部门主管' },
    reviewer: { label: '复核员' },
    agent: { label: '处置人' },
    reporter: { label: '上报人' }
  };
  var LEVEL_LABELS = {
    super_admin: '超级管理员', admin: '管理员', supervisor: '部门主管',
    reviewer: '复核员', agent: '处置人', reporter: '上报人'
  };
  var LEVEL_KIND = {
    super_admin: 'super', admin: 'admin', supervisor: 'supervisor',
    reviewer: 'reviewer', agent: 'agent', reporter: 'reporter'
  };
  var TYPE_LABELS = {
    reporter: '上报人', agent: '处置人', reviewer: '复核员',
    supervisor: '部门主管', admin: '管理员', super: '超级管理员（谨慎）'
  };
  var TYPE_RANK = { super: 0, admin: 1, supervisor: 2, reviewer: 3, agent: 4, reporter: 5 };
  var ROLE_CHIPS = [
    ['all', '全部'], ['manager', '管理账号'], ['supervisor', '主管'],
    ['reviewer', '复核员'], ['agent', '处置人'], ['reporter', '上报人']
  ];
  var SETTINGS_CATEGORY_FALLBACK = [
    { key: 'auth', label: '登录与会话' },
    { key: 'user', label: '账号' },
    { key: 'hazard', label: '事件处置' },
    { key: 'review', label: '复核督办' },
    { key: 'config', label: '配置与系统' },
    { key: 'system', label: '系统' },
    { key: 'notification', label: '通知' },
    { key: 'assistant', label: '助手' },
    { key: 'risk', label: '风险预警' },
    { key: 'accountability', label: '督办问责' }
  ];
  var DETAIL_LEVELS = [['basic', '精简'], ['standard', '标准'], ['full', '完整']];

  // ---------------- 基础工具 ----------------
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  function q(sel) { return document.querySelector(sel); }
  function hasOwn(obj, key) { return !!obj && Object.prototype.hasOwnProperty.call(obj, key); }
  function toast(msg) {
    if (window.CHAPP && window.CHAPP.toast) { window.CHAPP.toast(msg); return; }
    var el = document.getElementById('toast');
    if (!el) { return; }
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { el.classList.add('hidden'); }, 2200);
  }
  function modalOpen(title, body, footer) {
    if (window.CHAPP && window.CHAPP.openModal) { window.CHAPP.openModal(title, body, footer); return true; }
    return false;
  }
  function modalClose() { if (window.CHAPP && window.CHAPP.closeModal) { window.CHAPP.closeModal(); } }
  function currentUser() { return (CH.state && CH.state.user) || {}; }
  function perm() { return (CH.perm && CH.perm.of) ? CH.perm.of(currentUser()) : {}; }
  function flag(v) { return v === true || v === 1 || v === '1' || v === 'true'; }
  function truthy(v) { return v === true || v === 1 || v === '1' || v === 'true'; }
  function isSuper(u) { return !!u && flag(u.is_super); }
  function isSupervisor(u) { return !!u && flag(u.is_supervisor); }
  function isReviewer(u) { return !!u && flag(u.is_reviewer); }
  function isAdminFlag(u) {
    if (!u || isSuper(u)) { return false; }
    if (hasOwn(u, 'is_admin') && u.is_admin !== undefined && u.is_admin !== null) { return flag(u.is_admin); }
    // 兼容旧响应：没有 is_admin 字段时，仅 role=admin 且无其它细分身份按旧管理员识别。
    return u.role === 'admin' && !flag(u.is_supervisor) && !flag(u.is_reviewer);
  }
  function accountKind(u) {
    if (!u) { return 'reporter'; }
    if (u.account_level && Object.prototype.hasOwnProperty.call(LEVEL_KIND, u.account_level)) { return LEVEL_KIND[u.account_level]; }
    if (isSuper(u)) { return 'super'; }
    if (isAdminFlag(u)) { return 'admin'; }
    if (isSupervisor(u)) { return 'supervisor'; }
    if (isReviewer(u)) { return 'reviewer'; }
    if (u.role === 'agent') { return 'agent'; }
    return 'reporter';
  }
  function isActive(u) { return !u || !u.status || u.status === 'active'; }
  function sameDept(a, b) {
    return String((a && a.dept) || '').trim() === String((b && b.dept) || '').trim();
  }
  function initial(name) {
    var s = String(name == null ? '' : name).trim();
    return s ? s.charAt(0) : '?';
  }
  function pad2(n) { return n < 10 ? '0' + n : '' + n; }
  function fmtDateTime(s) {
    if (!s) { return '—'; }
    var d = new Date(s);
    if (isNaN(d.getTime())) { return String(s); }
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' +
      pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  }
  function genPassword() {
    var chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789';
    var out = '';
    var buf = null;
    try {
      if (window.crypto && window.crypto.getRandomValues) {
        buf = new Uint32Array(10);
        window.crypto.getRandomValues(buf);
      }
    } catch (e) { buf = null; }
    for (var i = 0; i < 10; i++) {
      var n = buf ? buf[i] : Math.floor(Math.random() * 0xFFFFFFFF);
      out += chars.charAt(n % chars.length);
    }
    return out;
  }
  function valueOf(sel) {
    var el = q(sel);
    return el ? String(el.value == null ? '' : el.value) : '';
  }
  function viewOf(pageClass) {
    var v = q('#view');
    return (v && v.isConnected && v.classList.contains(pageClass)) ? v : null;
  }

  // ---------------- 账号管理 ----------------
  function operatorSupervisorOnly() {
    var me = currentUser();
    var p = perm();
    var superOrAdmin = !!(p.is_super || p.is_admin || isSuper(me) || isAdminFlag(me));
    return !superOrAdmin && !!(p.is_supervisor || isSupervisor(me));
  }
  function allowedTypes() {
    var p = perm();
    if (p.is_super) { return ['reporter', 'agent', 'reviewer', 'supervisor', 'admin', 'super']; }
    if (p.is_admin) { return ['reporter', 'agent', 'reviewer', 'supervisor']; }
    if (p.is_supervisor) { return ['reporter', 'agent']; }
    return [];
  }
  function typePayload(type) {
    var out = { role: 'reporter', is_super: false, is_admin: false, is_supervisor: false, is_reviewer: false };
    if (type === 'super') { out.role = 'admin'; out.is_super = true; }
    else if (type === 'admin') { out.role = 'admin'; out.is_admin = true; }
    else if (type === 'supervisor') { out.role = 'admin'; out.is_supervisor = true; }
    else if (type === 'reviewer') { out.role = 'admin'; out.is_reviewer = true; }
    else if (type === 'agent') { out.role = 'agent'; }
    return out;
  }
  function isManageable(u) {
    if (!u) { return false; }
    // 自己的账号始终只读，避免误停用 / 误改自身（即使后端把自身标为 manageable）。
    if (Number(u.id) === Number(currentUser().id)) { return false; }
    if (hasOwn(u, 'manageable') && u.manageable !== undefined && u.manageable !== null) { return truthy(u.manageable); }
    // 后端未返回 manageable 时的本地兜底；字段存在时始终以字段为准。
    var me = currentUser();
    var p = perm();
    if (!p.can_manage_users) { return false; }
    var kind = accountKind(u);
    if (p.is_super || isSuper(me)) { return true; }
    if (p.is_admin || isAdminFlag(me)) { return kind !== 'super' && kind !== 'admin'; }
    if (p.is_supervisor || isSupervisor(me)) {
      return sameDept(me, u) && (kind === 'reporter' || kind === 'agent') && !isSupervisor(u) && !isReviewer(u) && !isSuper(u) && !isAdminFlag(u);
    }
    return false;
  }
  function findAccount(id) {
    var byId = state.accounts.byId || {};
    return byId[Number(id)] || null;
  }
  function mergeUser(base, extra) {
    var out = {};
    var k;
    if (base) { for (k in base) { if (hasOwn(base, k)) { out[k] = base[k]; } } }
    if (extra) { for (k in extra) { if (hasOwn(extra, k) && extra[k] !== undefined) { out[k] = extra[k]; } } }
    return out;
  }
  function groupKey(dept) { return 'd:' + String(dept == null ? '' : dept); }
  function groupName(dept) {
    var d = String(dept == null ? '' : dept).trim();
    return d || '未分组';
  }
  /** 合并 /admin/users 与 /admin/account-groups，按 id 去重并补齐主管成员。 */
  function normalizeAccounts(groupsRaw, usersRaw) {
    var byId = {};
    var order = [];
    function add(u) {
      if (!u || u.id === undefined || u.id === null) { return; }
      var id = Number(u.id);
      if (!id) { return; }
      byId[id] = mergeUser(byId[id], u);
      if (order.indexOf(id) < 0) { order.push(id); }
    }
    (usersRaw || []).forEach(add);
    var groups = [];
    (groupsRaw || []).forEach(function (g) {
      if (!g || typeof g !== 'object') { return; }
      var supervisors = Array.isArray(g.supervisors) ? g.supervisors.filter(Boolean) : [];
      var members = Array.isArray(g.members) ? g.members.filter(Boolean) : [];
      supervisors.forEach(add);
      members.forEach(add);
      var memberIds = [];
      var seen = {};
      function pushId(u) {
        if (!u || u.id === undefined || u.id === null) { return; }
        var id = Number(u.id);
        if (!id || seen[id]) { return; }
        seen[id] = 1;
        if (byId[id]) { memberIds.push(id); }
      }
      members.forEach(pushId);
      supervisors.forEach(pushId);
      var supervisorIds = [];
      supervisors.forEach(function (su) {
        var sid = Number(su.id);
        if (sid && byId[sid] && supervisorIds.indexOf(sid) < 0) { supervisorIds.push(sid); }
      });
      groups.push({ dept: g.dept == null ? '' : String(g.dept), memberIds: memberIds, supervisorIds: supervisorIds });
    });
    if (!groups.length && (usersRaw || []).length) {
      // 分组接口不可用时按部门兜底合成账号组。
      var map = {};
      var keys = [];
      (usersRaw || []).forEach(function (u) {
        if (!u || u.id === undefined || u.id === null) { return; }
        var d = u.dept == null ? '' : String(u.dept);
        if (!map[d]) { map[d] = { dept: d, memberIds: [], supervisorIds: [] }; keys.push(d); }
        var id = Number(u.id);
        if (!id || map[d].memberIds.indexOf(id) >= 0) { return; }
        map[d].memberIds.push(id);
        if (isSupervisor(u)) { map[d].supervisorIds.push(id); }
      });
      keys.sort(function (a, b) {
        if (!a && b) { return 1; }
        if (a && !b) { return -1; }
        return a.localeCompare(b, 'zh-CN');
      });
      groups = keys.map(function (k) { return map[k]; });
    }
    // 未落在任何组里的账号按部门补入，避免用户列表与账号组接口短暂不一致时丢账号。
    var covered = {};
    groups.forEach(function (g) { g.memberIds.forEach(function (id) { covered[id] = 1; }); });
    order.forEach(function (id) {
      if (covered[id]) { return; }
      var u = byId[id];
      var d = u.dept == null ? '' : String(u.dept);
      var g = null;
      groups.forEach(function (x) { if (x.dept === d) { g = x; } });
      if (!g) { g = { dept: d, memberIds: [], supervisorIds: [] }; groups.push(g); }
      g.memberIds.push(id);
      covered[id] = 1;
      if (isSupervisor(u) && g.supervisorIds.indexOf(id) < 0) { g.supervisorIds.push(id); }
    });
    groups.forEach(function (g) {
      g.memberIds.forEach(function (id) {
        var u = byId[id];
        if (isSupervisor(u) && g.supervisorIds.indexOf(id) < 0) { g.supervisorIds.push(id); }
      });
    });
    var users = order.map(function (id) { return byId[id]; });
    return { groups: groups, users: users, byId: byId };
  }

  function noPermissionView(title, sub) {
    return '<div class="adm-view org-view org-denied"><div class="adm-state"><div class="adm-state-title">' + esc(title) + '</div>' +
      '<div class="adm-state-sub">' + esc(sub) + '</div></div></div>';
  }
  function loadingView(text) {
    return '<div class="adm-view org-view"><div class="adm-state"><div class="adm-loading-dots"></div>' +
      '<div class="adm-state-title">' + esc(text || '加载中…') + '</div></div></div>';
  }
  function errorView(message, retryExpr) {
    return '<div class="adm-view org-view"><div class="adm-state"><div class="adm-state-title">加载失败</div>' +
      '<div class="adm-state-sub">' + esc(message || '请稍后重试') + '</div>' +
      '<button type="button" class="btn primary" onclick="' + retryExpr + '">重新加载</button></div></div>';
  }

  function setAccountsMessage(msg) {
    var a = state.accounts;
    a.msg = msg || '';
    var el = q('#org-accounts-msg');
    if (!el) { return; }
    el.textContent = a.msg;
    el.classList.toggle('hidden', !a.msg);
  }
  function syncAccountsRefreshState() {
    var a = state.accounts;
    var btn = q('#org-refresh-btn');
    if (!btn) { return; }
    var loading = a.status === 'loading';
    btn.disabled = loading;
    btn.textContent = loading ? '刷新中…' : '刷新';
    var groups = q('#org-groups');
    if (groups) { groups.setAttribute('aria-busy', loading ? 'true' : 'false'); }
  }

  async function loadAccounts() {
    if (state.tab !== 'accounts') { return; }
    if (!perm().can_manage_users) { paintAccounts(); return; }
    var a = state.accounts;
    var v = viewOf('page-accounts');
    if (!v) { return; }
    var seq = ++a.seq;
    var hasData = !!(a.users.length || a.groups.length);
    a.status = 'loading';
    a.error = '';
    if (!hasData) { paintAccounts(); } else { syncAccountsRefreshState(); }
    var results;
    try {
      results = await Promise.allSettled([API.listAccountGroups(), API.listAdminUsers()]);
    } catch (e) {
      results = [{ status: 'rejected', reason: e }, { status: 'rejected', reason: e }];
    }
    if (seq !== a.seq || state.tab !== 'accounts' || !v.isConnected || !v.classList.contains('page-accounts')) { return; }
    var groupsRes = results[0] || {};
    var usersRes = results[1] || {};
    var groupsOk = groupsRes.status === 'fulfilled' && Array.isArray(groupsRes.value);
    var usersOk = usersRes.status === 'fulfilled' && Array.isArray(usersRes.value);
    if (!groupsOk && !usersOk) {
      var msg = (groupsRes.reason && groupsRes.reason.message) || (usersRes.reason && usersRes.reason.message) || '加载失败';
      a.status = 'error';
      a.error = msg;
      paintAccounts();
      return;
    }
    var norm = normalizeAccounts(groupsOk ? groupsRes.value : [], usersOk ? usersRes.value : []);
    a.groups = norm.groups;
    a.users = norm.users;
    a.byId = norm.byId;
    a.status = 'ready';
    a.error = '';
    if (a.msg) { a.msg = ''; }
    paintAccounts();
  }
  function refreshAccounts() {
    state.accounts.msg = '';
    loadAccounts();
  }

  function statCard(label, value, sub) {
    return '<div class="org-stat"><span class="org-stat-label">' + esc(label) + '</span>' +
      '<b class="org-stat-value">' + esc(value) + '</b><small>' + esc(sub) + '</small></div>';
  }
  function deptListHtml(groups, users) {
    var seen = {};
    var out = [];
    function add(d) {
      var s = String(d == null ? '' : d).trim();
      if (!s || seen[s]) { return; }
      seen[s] = 1;
      out.push(s);
    }
    (groups || []).forEach(function (g) { add(g.dept); });
    (users || []).forEach(function (u) { add(u.dept); });
    out.sort(function (a, b) { return a.localeCompare(b, 'zh-CN'); });
    return '<datalist id="org-dept-list">' + out.map(function (d) { return '<option value="' + esc(d) + '"></option>'; }).join('') + '</datalist>';
  }
  function accountHeader() {
    var me = currentUser();
    var p = perm();
    if (p.is_super || isSuper(me)) {
      return {
        title: '超级管理员 · 管理全部账号，按部门账号组查看',
        sub: '可新增、编辑、重置密码、停用 / 启用或删除全部账号；管理员负责主管部门与员工账号，部门主管仅管理本部门员工。'
      };
    }
    if (p.is_admin || isAdminFlag(me)) {
      return {
        title: '管理员 · 管理主管部门与员工账号',
        sub: '可管理所有非超级管理员账号：部门主管、复核员、处置人与上报人；不能新增或修改超级管理员 / 管理员账号。'
      };
    }
    return {
      title: '部门主管 · 管理 ' + (String(me.dept || '').trim() || '本部门') + ' 账号',
      sub: '仅可管理本部门普通员工账号；新增员工自动归属本部门并由你直接管理，不能跨部门或授予管理身份。'
    };
  }
  function paintAccounts() {
    if (state.tab !== 'accounts') { return; }
    var v = viewOf('page-accounts');
    if (!v) { return; }
    if (!perm().can_manage_users) {
      v.innerHTML = noPermissionView('无账号管理权限', '当前账号没有账号管理权限（仅超级管理员、管理员与部门主管可管理范围内账号）。');
      return;
    }
    var a = state.accounts;
    if (a.status === 'loading' && !a.users.length && !a.groups.length) {
      v.innerHTML = loadingView('加载账号与部门账号组…');
      return;
    }
    if (a.status === 'error' && !a.users.length && !a.groups.length) {
      v.innerHTML = errorView(a.error, 'CH.org.refreshAccounts()');
      return;
    }
    var head = accountHeader();
    var users = a.users || [];
    var total = users.length;
    var activeCount = users.filter(isActive).length;
    var supCount = users.filter(isSupervisor).length;
    var adminCount = users.filter(function (u) { return isSuper(u) || isAdminFlag(u); }).length;
    var errorHtml = (a.status === 'error' && a.error)
      ? '<div class="banner warn org-accounts-msg">加载失败：' + esc(a.error) + ' <button type="button" class="btn small" onclick="CH.org.refreshAccounts()">重试</button></div>'
      : '';
    v.innerHTML = '<div class="adm-view org-view org-accounts">' +
      '<div class="org-head"><div class="org-head-main"><h2>' + esc(head.title) + '</h2><p>' + esc(head.sub) + '</p></div>' +
      '<div class="org-head-actions"><button type="button" class="btn" id="org-refresh-btn" onclick="CH.org.refreshAccounts()">刷新</button>' +
      '<button type="button" class="btn primary" onclick="CH.org.openAccountForm(0)">＋ 新增账号</button></div></div>' +
      errorHtml +
      '<div id="org-accounts-msg" class="banner warn org-accounts-msg' + (a.msg ? '' : ' hidden') + '">' + esc(a.msg || '') + '</div>' +
      deptListHtml(a.groups, users) +
      '<div class="org-stats">' +
        statCard('账号总数', total, '当前范围') +
        statCard('启用账号', activeCount, '状态为启用') +
        statCard('部门主管', supCount, '部门负责人') +
        statCard('管理员', adminCount, '含超级管理员') +
      '</div>' +
      '<div class="org-toolbar adm-card"><div class="org-toolbar-row">' +
        '<label class="org-search"><span class="org-sr">搜索账号</span>' +
        '<input class="input" id="org-account-search" type="search" autocomplete="off" placeholder="搜索姓名 / 账号 / 职务 / 部门" value="' + esc(a.q) + '" oninput="CH.org.setAccountQuery(this.value)" /></label>' +
        '<div id="org-role-chips" class="org-chips tabs"></div>' +
        '<div class="org-toolbar-actions"><button type="button" class="btn small" onclick="CH.org.setAllCollapsed(false)">全部展开</button>' +
        '<button type="button" class="btn small" onclick="CH.org.setAllCollapsed(true)">全部折叠</button></div>' +
      '</div></div>' +
      '<div id="org-groups" class="org-groups"></div>' +
      '</div>';
    renderAccountChips();
    renderAccountGroups();
    syncAccountsRefreshState();
  }

  function roleChipCounts(users) {
    var counts = { all: users.length, manager: 0, supervisor: 0, reviewer: 0, agent: 0, reporter: 0 };
    users.forEach(function (u) {
      var k = accountKind(u);
      if (k === 'super' || k === 'admin') { counts.manager++; }
      else if (hasOwn(counts, k)) { counts[k]++; }
    });
    return counts;
  }
  function renderAccountChips() {
    var box = q('#org-role-chips');
    if (!box) { return; }
    var a = state.accounts;
    var counts = roleChipCounts(a.users || []);
    box.innerHTML = ROLE_CHIPS.map(function (c) {
      return '<button type="button" class="chip' + (a.roleFilter === c[0] ? ' active' : '') + '" onclick="CH.org.setRoleFilter(\'' + c[0] + '\')">' +
        c[1] + ' <span class="org-chip-count">' + (counts[c[0]] || 0) + '</span></button>';
    }).join('');
  }
  function setRoleFilter(key) {
    var ok = ROLE_CHIPS.some(function (c) { return c[0] === key; });
    state.accounts.roleFilter = ok ? key : 'all';
    renderAccountChips();
    renderAccountGroups();
  }
  function setAccountQuery(val) {
    state.accounts.q = String(val == null ? '' : val);
    renderAccountGroups();
  }
  function setAllCollapsed(collapsed) {
    var a = state.accounts;
    (a.groups || []).forEach(function (g) {
      var key = groupKey(g.dept);
      if (collapsed) { a.collapsed[key] = true; } else { delete a.collapsed[key]; }
    });
    renderAccountGroups();
  }
  function toggleGroup(dept) {
    var a = state.accounts;
    var key = groupKey(dept);
    if (a.collapsed[key]) { delete a.collapsed[key]; } else { a.collapsed[key] = true; }
    renderAccountGroups();
  }

  function managerText(u, g, byId) {
    if (u.manager_id && byId[Number(u.manager_id)]) {
      return '主管：' + (byId[Number(u.manager_id)].name || ('#' + u.manager_id));
    }
    var kind = accountKind(u);
    if (kind === 'super' || kind === 'admin') { return '直接管理'; }
    var gs = null;
    (g.supervisorIds || []).forEach(function (id) {
      if (gs) { return; }
      var su = byId[id];
      if (su && Number(su.id) !== Number(u.id)) { gs = su; }
    });
    return gs ? ('主管：' + (gs.name || '—')) : '直接管理';
  }
  function memberActionsHtml(u) {
    if (!isManageable(u)) { return '<div class="org-member-actions"><span class="org-readonly">只读</span></div>'; }
    var id = Number(u.id);
    var active = isActive(u);
    var busy = !!state.accounts.busy[id];
    var dis = busy ? ' disabled' : '';
    return '<div class="org-member-actions">' +
      '<button type="button" class="btn small ghost" data-org-action="edit" data-id="' + id + '"' + dis + '>编辑</button>' +
      '<button type="button" class="btn small ghost" data-org-action="reset" data-id="' + id + '"' + dis + '>重置密码</button>' +
      '<button type="button" class="btn small" data-org-action="toggle" data-id="' + id + '"' + dis + '>' + (active ? '停用' : '启用') + '</button>' +
      '<button type="button" class="btn small danger" data-org-action="delete" data-id="' + id + '"' + dis + '>删除</button>' +
      '</div>';
  }
  function memberHtml(u, g, byId) {
    var kind = accountKind(u);
    var active = isActive(u);
    var me = currentUser();
    var roleTitle = (u.title && String(u.title).trim()) ? String(u.title).trim() : KIND[kind].label;
    var mgr = managerText(u, g, byId);
    return '<div class="org-member" data-user-id="' + Number(u.id) + '">' +
      '<span class="org-avatar" aria-hidden="true">' + esc(initial(u.name)) + '</span>' +
      '<div class="org-member-main">' +
        '<div class="org-member-top"><b class="org-member-name">' + esc(u.name || '—') + '</b>' +
          (u.username ? '<span class="org-username">@' + esc(u.username) + '</span>' : '') +
          '<span class="badge org-kind org-kind-' + kind + '">' + esc(KIND[kind].label) + '</span>' +
          (Number(u.id) === Number(me.id) ? '<span class="badge org-self">本人</span>' : '') +
          (!active ? '<span class="badge org-status-off">已停用</span>' : '') +
        '</div>' +
        '<div class="org-member-sub"><span>' + esc(roleTitle) + '</span><span class="org-sep">·</span><span>' + esc(mgr) + '</span></div>' +
      '</div>' + memberActionsHtml(u) + '</div>';
  }
  function memberSort(x, y) {
    var ax = isActive(x) ? 0 : 1;
    var ay = isActive(y) ? 0 : 1;
    if (ax !== ay) { return ax - ay; }
    var kx = TYPE_RANK[accountKind(x)];
    var ky = TYPE_RANK[accountKind(y)];
    kx = kx === undefined ? 9 : kx;
    ky = ky === undefined ? 9 : ky;
    if (kx !== ky) { return kx - ky; }
    return String(x.name || '').localeCompare(String(y.name || ''), 'zh-CN') || (Number(x.id) - Number(y.id));
  }
  function renderAccountGroups() {
    var box = q('#org-groups');
    if (!box) { return; }
    var a = state.accounts;
    var users = a.users || [];
    var byId = a.byId || {};
    if (!users.length && !(a.groups || []).length) {
      box.innerHTML = '<div class="adm-state"><div class="adm-state-title">暂无账号</div>' +
        '<div class="adm-state-sub">当前范围内没有账号；可点击“新增账号”创建。</div></div>';
      return;
    }
    var qtext = String(a.q || '').trim().toLowerCase();
    var rf = a.roleFilter || 'all';
    var filtering = !!(qtext || rf !== 'all');
    var html = '';
    var shown = 0;
    (a.groups || []).forEach(function (g) {
      var members = [];
      (g.memberIds || []).forEach(function (id) {
        var u = byId[id];
        if (u && members.indexOf(u) < 0) { members.push(u); }
      });
      var supers = [];
      (g.supervisorIds || []).forEach(function (id) {
        var u = byId[id];
        if (u && supers.indexOf(u) < 0) { supers.push(u); }
      });
      var deptName = groupName(g.dept);
      var deptMatch = !!qtext && (String(g.dept || '').toLowerCase().indexOf(qtext) >= 0 || deptName.toLowerCase().indexOf(qtext) >= 0);
      var filtered = members.filter(function (u) {
        var k = accountKind(u);
        if (rf === 'manager') { if (k !== 'super' && k !== 'admin') { return false; } }
        else if (rf !== 'all' && k !== rf) { return false; }
        if (!qtext || deptMatch) { return true; }
        var hay = [u.name, u.username, u.title, u.dept, KIND[k].label, u.account_level, isActive(u) ? '启用' : '停用'].join(' ').toLowerCase();
        return hay.indexOf(qtext) >= 0;
      });
      if (filtering && !filtered.length) { return; }
      filtered.sort(memberSort);
      shown++;
      var key = groupKey(g.dept);
      var collapsed = !!a.collapsed[key];
      var activeCount = members.filter(isActive).length;
      var supHtml = supers.length
        ? supers.map(function (su) {
            var title = su.title && su.title !== su.name ? '<span> · ' + esc(su.title) + '</span>' : '';
            return '<span class="org-sup-tag"><b>' + esc(su.name || '—') + '</b>' + title + '</span>';
          }).join('')
        : '<span class="org-sup-none">暂无主管</span>';
      var filteredNote = filtering ? '<span class="org-group-filtered">筛选后 ' + filtered.length + ' 个</span>' : '';
      html += '<section class="adm-card org-group' + (collapsed ? ' is-collapsed' : '') + '" data-group="' + esc(g.dept) + '">' +
        '<button type="button" class="org-group-head" data-org-action="toggle-group" data-dept="' + esc(g.dept) + '" aria-expanded="' + (!collapsed) + '">' +
          '<span class="org-group-caret" aria-hidden="true">' + (collapsed ? '▸' : '▾') + '</span>' +
          '<span class="org-group-title">' + esc(deptName) + '</span>' +
          '<span class="org-group-count"><b>' + members.length + '</b> 个账号</span>' +
          '<span class="org-group-count">启用 <b>' + activeCount + '</b></span>' + filteredNote +
          '<span class="org-group-sups"><span class="org-group-sup-label">主管</span>' + supHtml + '</span>' +
          '<span class="org-group-toggle">' + (collapsed ? '展开' : '收起') + '</span>' +
        '</button>' +
        '<div class="org-group-body' + (collapsed ? ' hidden' : '') + '">' +
          (filtered.length
            ? filtered.map(function (u) { return memberHtml(u, g, byId); }).join('')
            : '<div class="org-empty-inline">该部门暂无账号</div>') +
        '</div></section>';
    });
    if (!shown) {
      html = '<div class="adm-state"><div class="adm-state-title">' + (filtering ? '没有匹配的账号' : '暂无账号') + '</div>' +
        '<div class="adm-state-sub">' + (filtering ? '可调整搜索关键词或角色筛选' : '当前范围内没有账号') + '</div></div>';
    }
    box.innerHTML = html;
    if (!box._orgBound) {
      box.addEventListener('click', onGroupsClick);
      box._orgBound = true;
    }
  }
  function onGroupsClick(ev) {
    var btn = ev.target && ev.target.closest ? ev.target.closest('[data-org-action]') : null;
    if (!btn) { return; }
    var action = btn.getAttribute('data-org-action');
    if (action === 'toggle-group') {
      ev.preventDefault();
      toggleGroup(btn.getAttribute('data-dept') || '');
      return;
    }
    var id = Number(btn.getAttribute('data-id') || 0);
    if (!id) { return; }
    if (action === 'edit') { openAccountForm(id); }
    else if (action === 'reset') { openResetPassword(id); }
    else if (action === 'toggle') { toggleAccountStatus(id); }
    else if (action === 'delete') { openDeleteAccount(id); }
  }

  function showFormError(msg) {
    var el = q('#org-form-error');
    if (!el) { if (msg) { toast(msg); } return; }
    el.textContent = msg || '';
    el.classList.toggle('hidden', !msg);
  }
  function setFormSaving(saving) {
    var a = state.accounts;
    a.saving = !!saving;
    var btn = q('#org-form-submit');
    if (btn) {
      btn.disabled = !!saving;
      btn.textContent = saving ? '保存中…' : (a.formMode === 'edit' ? '保存修改' : '创建账号');
    }
  }
  function managerFieldVisible(type) {
    return !operatorSupervisorOnly() && type !== 'admin' && type !== 'super';
  }
  function fillManagerSelect(preferValue) {
    var sel = q('#org-f-manager');
    if (!sel) { return; }
    var typeEl = q('#org-f-type');
    var type = typeEl ? typeEl.value : 'reporter';
    if (!managerFieldVisible(type)) { sel.innerHTML = ''; return; }
    var a = state.accounts;
    var editing = a.formMode === 'edit' ? findAccount(a.formId) : null;
    var current = (preferValue === undefined)
      ? String(sel.value || '')
      : String(preferValue == null ? '' : preferValue);
    var cands = [];
    (a.users || []).forEach(function (u) {
      if (!isActive(u)) { return; }
      if (editing && Number(u.id) === Number(editing.id)) { return; }
      var k = accountKind(u);
      if (type === 'reporter' || type === 'agent') { if (k === 'supervisor') { cands.push(u); } }
      else if (k === 'admin' || k === 'super') { cands.push(u); }
    });
    var dept = editing ? String(editing.dept || '') : valueOf('#org-f-dept').trim();
    cands.sort(function (x, y) {
      var kx = accountKind(x);
      var ky = accountKind(y);
      var sx = (type === 'reporter' || type === 'agent') ? (String(x.dept || '') === dept ? 0 : 1) : (TYPE_RANK[kx] === undefined ? 9 : TYPE_RANK[kx]);
      var sy = (type === 'reporter' || type === 'agent') ? (String(y.dept || '') === dept ? 0 : 1) : (TYPE_RANK[ky] === undefined ? 9 : TYPE_RANK[ky]);
      if (sx !== sy) { return sx - sy; }
      return String(x.name || '').localeCompare(String(y.name || ''), 'zh-CN') || (Number(x.id) - Number(y.id));
    });
    var opts = '<option value="">未指定</option>';
    var found = false;
    cands.forEach(function (u) {
      var id = String(u.id);
      if (id === current) { found = true; }
      opts += '<option value="' + esc(id) + '"' + (id === current ? ' selected' : '') + '>' +
        esc(u.name || '—') + (u.username ? ' · ' + esc(u.username) : '') + ' · ' + esc(KIND[accountKind(u)].label) + (u.dept ? ' · ' + esc(u.dept) : '') + '</option>';
    });
    if (current && !found) {
      var cu = findAccount(current);
      if (cu) {
        opts += '<option value="' + esc(current) + '" selected>' + esc(cu.name || '—') +
          (cu.username ? ' · ' + esc(cu.username) : '') + ' · ' + esc(KIND[accountKind(cu)].label) +
          (cu.dept ? ' · ' + esc(cu.dept) : '') + '</option>';
      }
    }
    sel.innerHTML = opts;
    if (current) { sel.value = current; }
  }
  function syncFormFields() {
    var supervisorOp = operatorSupervisorOnly();
    var typeEl = q('#org-f-type');
    var type = typeEl ? typeEl.value : 'reporter';
    var mgrField = q('#org-f-manager-field');
    if (mgrField) { mgrField.classList.toggle('hidden', !managerFieldVisible(type)); }
    var statusField = q('#org-f-status-field');
    if (statusField) { statusField.classList.toggle('hidden', state.accounts.formMode !== 'edit'); }
    var deptEl = q('#org-f-dept');
    if (deptEl && supervisorOp) {
      deptEl.readOnly = true;
      deptEl.setAttribute('aria-readonly', 'true');
      deptEl.setAttribute('title', '部门主管只能管理本部门，部门固定为本部门');
    }
  }
  function onFormTypeChange() {
    syncFormFields();
    // 切换账号类型后，原主管候选身份可能不再适用，重置为未指定，交由操作者重新选择。
    fillManagerSelect('');
  }

  function openAccountForm(id) {
    var p = perm();
    if (!p.can_manage_users) { toast('无账号管理权限'); return; }
    var a = state.accounts;
    var editing = id ? findAccount(id) : null;
    if (id && !editing) { toast('账号不存在或列表尚未加载'); return; }
    if (editing && !isManageable(editing)) { toast('该账号不在可管理范围内（只读）'); return; }
    var types = allowedTypes();
    if (!types.length) { toast('当前账号无权新增或编辑账号'); return; }
    var origType = editing ? accountKind(editing) : 'reporter';
    if (editing && types.indexOf(origType) < 0) { toast('当前账号无权编辑该类型账号'); return; }
    var supervisorOp = operatorSupervisorOnly();
    var me = currentUser();
    var deptVal = editing ? String(editing.dept || '') : (supervisorOp ? String(me.dept || '') : '');
    var optTypes = types.map(function (t) {
      return '<option value="' + t + '"' + (t === origType ? ' selected' : '') + '>' + esc(TYPE_LABELS[t] || t) + '</option>';
    }).join('');
    var deptField = supervisorOp
      ? '<input class="input" id="org-f-dept" value="' + esc(deptVal) + '" readonly aria-readonly="true" />'
      : '<input class="input" id="org-f-dept" list="org-dept-list" maxlength="50" value="' + esc(deptVal) + '" placeholder="选择或输入部门" autocomplete="off" />';
    var pwLabel = editing ? '新密码（留空不修改）' : '初始密码（留空自动生成）';
    var pwPlaceholder = editing ? '留空则保持原密码不变' : '留空将自动生成随机密码';
    var statusField = editing
      ? '<label class="field" id="org-f-status-field"><span>状态</span><select id="org-f-status">' +
          '<option value="active"' + (isActive(editing) ? ' selected' : '') + '>启用</option>' +
          '<option value="disabled"' + (!isActive(editing) ? ' selected' : '') + '>停用</option>' +
        '</select></label>'
      : '';
    var operatorHint = supervisorOp
      ? '主管新增员工仅能选择上报人或处置人；部门固定为本部门，直接主管固定为本人。'
      : (p.is_admin
        ? '管理员可管理所有非超级管理员账号；不能新增或修改管理员 / 超级管理员。'
        : '超级管理员可管理全部账号；请谨慎授予管理员或超级管理员身份。');
    var body = '<div id="org-form-error" class="banner warn hidden" role="alert"></div>' +
      '<div class="org-form-grid">' +
        '<label class="field"><span>姓名 *</span><input class="input" id="org-f-name" maxlength="50" autocomplete="off" value="' + esc(editing ? (editing.name || '') : '') + '" /></label>' +
        '<label class="field"><span>登录账号 *</span><input class="input" id="org-f-username" maxlength="50" autocomplete="off" value="' + esc(editing ? (editing.username || '') : '') + '" placeholder="字母、数字、下划线等" /></label>' +
        '<label class="field"><span>' + pwLabel + '</span><input class="input" id="org-f-password" type="password" maxlength="100" autocomplete="new-password" placeholder="' + pwPlaceholder + '" /></label>' +
        '<label class="field"><span>部门' + (supervisorOp ? '（本部门）' : '') + '</span>' + deptField + '</label>' +
        '<label class="field"><span>职务</span><input class="input" id="org-f-title" maxlength="50" autocomplete="off" value="' + esc(editing ? (editing.title || '') : '') + '" placeholder="如：保卫科主管 / 保洁员" /></label>' +
        '<label class="field"><span>账号类型 *</span><select id="org-f-type" onchange="CH.org.onFormTypeChange()">' + optTypes + '</select></label>' +
        '<label class="field" id="org-f-manager-field"><span>直接主管</span><select id="org-f-manager"></select></label>' +
        statusField +
      '</div>' +
      '<p class="org-hint">' + esc(operatorHint) + (supervisorOp ? '' : ' 切换账号类型后如未指定直接主管，将按所选类型保存；员工建议选择本部门主管。') + '</p>';
    var footer = '<button type="button" class="btn" onclick="CHAPP.closeModal()">取消</button>' +
      '<button type="button" class="btn primary" id="org-form-submit" onclick="CH.org.confirmAccountSave()">' + (editing ? '保存修改' : '创建账号') + '</button>';
    if (!modalOpen(editing ? ('编辑账号 · ' + (editing.name || '')) : '新增账号', body, footer)) { return; }
    a.formMode = editing ? 'edit' : 'create';
    a.formId = editing ? Number(editing.id) : 0;
    a.saving = false;
    syncFormFields();
    fillManagerSelect(editing ? (editing.manager_id == null ? '' : String(editing.manager_id)) : '');
  }

  function showCredentialModal(title, user, password) {
    var uname = (user && user.username) || '';
    var name = (user && user.name) || '';
    var body = '<div class="banner info org-cred-note">请立即保存以下凭据：关闭后不会再次显示该密码。</div>' +
      '<div class="org-cred">' +
        '<div class="org-cred-row"><span class="org-cred-label">姓名</span><span class="org-cred-value">' + esc(name || '—') + '</span></div>' +
        '<div class="org-cred-row"><span class="org-cred-label">登录账号</span><span class="org-cred-value org-mono" id="org-cred-username">' + esc(uname) + '</span>' +
          '<button type="button" class="btn small ghost" onclick="CH.org.copyCred(\'username\')">复制</button></div>' +
        '<div class="org-cred-row"><span class="org-cred-label">初始密码</span><span class="org-cred-value org-mono" id="org-cred-password">' + esc(password) + '</span>' +
          '<button type="button" class="btn small ghost" onclick="CH.org.copyCred(\'password\')">复制</button></div>' +
      '</div>' +
      '<p class="muted small">请通过安全方式告知账号使用人，并提醒其妥善保管密码；本页面不会保存或再次展示该密码。</p>';
    var footer = '<button type="button" class="btn" onclick="CH.org.copyCred(\'all\')">复制账号与密码</button>' +
      '<button type="button" class="btn primary" onclick="CHAPP.closeModal()">我已保存</button>';
    modalOpen(title, body, footer);
  }
  function copyCred(which) {
    var uEl = q('#org-cred-username');
    var pEl = q('#org-cred-password');
    var uname = uEl ? uEl.textContent : '';
    var pwd = pEl ? pEl.textContent : '';
    var text = which === 'username' ? uname : (which === 'password' ? pwd : ('登录账号：' + uname + '\n初始密码：' + pwd));
    if (!text) { return; }
    function fallback() {
      try {
        var ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.left = '-9999px';
        document.body.appendChild(ta);
        ta.select();
        var ok = document.execCommand('copy');
        document.body.removeChild(ta);
        toast(ok ? '已复制' : '复制失败，请手动选择复制');
      } catch (e) { toast('复制失败，请手动选择复制'); }
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { toast('已复制'); }, fallback);
    } else { fallback(); }
  }

  function finishAccountSave(isCreate, res, user, password, generated) {
    var a = state.accounts;
    a.saving = false;
    var shownPwd = password ? ((res && res.initial_password) ? res.initial_password : (generated || password)) : '';
    var username = (res && res.username) || (user && user.username) || '';
    var name = (res && res.name) || (user && user.name) || '';
    if (shownPwd) {
      showCredentialModal(isCreate ? '账号创建成功' : '账号已更新 · 新密码', { name: name, username: username }, shownPwd);
    } else {
      modalClose();
    }
    toast(isCreate ? '账号已创建' : '账号已更新');
    loadAccounts();
  }
  async function confirmAccountSave() {
    var a = state.accounts;
    if (a.saving || !a.formMode) { return; }
    var isCreate = a.formMode === 'create';
    var p = perm();
    var me = currentUser();
    var supervisorOp = operatorSupervisorOnly();
    var types = allowedTypes();
    function fail(msg) {
      a.saving = false;
      setFormSaving(false);
      showFormError(msg);
      toast(msg);
    }
    var name = valueOf('#org-f-name').trim();
    var username = valueOf('#org-f-username').trim();
    var password = valueOf('#org-f-password');
    var dept = valueOf('#org-f-dept').trim();
    var title = valueOf('#org-f-title').trim();
    var type = valueOf('#org-f-type') || 'reporter';
    if (!name) { return fail('请填写姓名'); }
    if (!username) { return fail('请填写登录账号'); }
    if (/\s/.test(username)) { return fail('登录账号不能包含空格'); }
    if (password && password.length < 6) { return fail('密码至少 6 位，或留空自动生成'); }
    if (types.indexOf(type) < 0) { return fail('当前账号无权设置该账号类型'); }
    if (supervisorOp && type !== 'reporter' && type !== 'agent') { return fail('部门主管只能新增或编辑上报人 / 处置人'); }
    var orig = isCreate ? null : findAccount(a.formId);
    if (!isCreate && (!orig || !isManageable(orig))) { return fail('该账号当前不可管理，请刷新后重试'); }
    var payload = {};
    var generated = '';
    try {
      a.saving = true;
      setFormSaving(true);
      showFormError('');
      if (isCreate) {
        payload.name = name;
        payload.username = username;
        payload.dept = supervisorOp ? String(me.dept || '') : dept;
        payload.title = title;
        var tp = typePayload(type);
        payload.role = tp.role;
        payload.is_super = tp.is_super;
        payload.is_admin = tp.is_admin;
        payload.is_supervisor = tp.is_supervisor;
        payload.is_reviewer = tp.is_reviewer;
        if (password) { payload.password = password; }
        else { generated = genPassword(); payload.password = generated; }
        if (supervisorOp) {
          payload.manager_id = Number(me.id);
        } else if (managerFieldVisible(type)) {
          var mgrVal = valueOf('#org-f-manager');
          if (mgrVal) { payload.manager_id = Number(mgrVal); }
        }
        var created = await API.createAdminUser(payload);
        finishAccountSave(true, created || {}, { name: name, username: username }, payload.password, generated);
        return;
      }
      var origType = accountKind(orig);
      if (name !== String(orig.name || '')) { payload.name = name; }
      if (username !== String(orig.username || '')) { payload.username = username; }
      if (!supervisorOp && dept !== String(orig.dept || '')) { payload.dept = dept; }
      if (title !== String(orig.title || '')) { payload.title = title; }
      if (password) { payload.password = password; }
      var origStatus = orig.status || 'active';
      var status = valueOf('#org-f-status') || origStatus;
      if (status !== origStatus) { payload.status = status; }
      if (type !== origType) {
        var tp2 = typePayload(type);
        payload.role = tp2.role;
        payload.is_super = tp2.is_super;
        payload.is_admin = tp2.is_admin;
        payload.is_supervisor = tp2.is_supervisor;
        payload.is_reviewer = tp2.is_reviewer;
      }
      if (!supervisorOp && managerFieldVisible(type)) {
        var oldMgr = (orig.manager_id === undefined || orig.manager_id === null || orig.manager_id === '') ? '' : String(orig.manager_id);
        var newMgr = valueOf('#org-f-manager');
        if (newMgr !== oldMgr) { payload.manager_id = newMgr ? Number(newMgr) : null; }
      }
      if (!Object.keys(payload).length) { return fail('未修改任何内容'); }
      var updated = await API.updateAdminUser(a.formId, payload);
      finishAccountSave(false, updated || {}, orig, payload.password ? payload.password : '', '');
    } catch (e) {
      fail((e && e.message) || '保存失败，请稍后重试');
    }
  }

  async function toggleAccountStatus(id) {
    var a = state.accounts;
    var u = findAccount(id);
    if (!u || !isManageable(u) || a.busy[id]) { return; }
    a.msg = '';
    setAccountsMessage('');
    a.busy[id] = true;
    renderAccountGroups();
    var next = isActive(u) ? 'disabled' : 'active';
    try {
      await API.updateAdminUser(Number(id), { status: next });
      delete a.busy[id];
      u.status = next;
      toast(next === 'active' ? '账号已启用' : '账号已停用');
      loadAccounts();
    } catch (e) {
      delete a.busy[id];
      setAccountsMessage((e && e.message) || '操作失败');
      renderAccountGroups();
      toast((e && e.message) || '操作失败');
    }
  }
  function openDeleteAccount(id) {
    var u = findAccount(id);
    if (!u) { toast('账号不存在或列表尚未加载'); return; }
    if (!isManageable(u)) { toast('该账号不可删除（只读）'); return; }
    var body = '<div id="org-delete-error" class="banner warn hidden" role="alert"></div>' +
      '<p>确认删除账号 <b>' + esc(u.name || '—') + '</b>' + (u.username ? '（' + esc(u.username) + '）' : '') + '？</p>' +
      '<p class="muted small">删除后不可恢复；若账号存在关联事件，请改用“停用”。</p>';
    var footer = '<button type="button" class="btn" onclick="CHAPP.closeModal()">取消</button>' +
      '<button type="button" class="btn danger" id="org-delete-submit" onclick="CH.org.confirmDeleteAccount(' + Number(id) + ')">确认删除</button>';
    modalOpen('删除账号', body, footer);
  }
  async function confirmDeleteAccount(id) {
    var a = state.accounts;
    var u = findAccount(id);
    if (!u || !isManageable(u) || a.busy[id]) { return; }
    a.busy[id] = true;
    var btn = q('#org-delete-submit');
    var errEl = q('#org-delete-error');
    if (btn) { btn.disabled = true; btn.textContent = '删除中…'; }
    if (errEl) { errEl.classList.add('hidden'); }
    try {
      await API.deleteAdminUser(Number(id));
      delete a.busy[id];
      modalClose();
      toast('账号已删除');
      loadAccounts();
    } catch (e) {
      delete a.busy[id];
      var msg = (e && e.message) || '删除失败';
      if (errEl) { errEl.textContent = msg; errEl.classList.remove('hidden'); }
      if (btn) { btn.disabled = false; btn.textContent = '确认删除'; }
      toast(msg);
    }
  }
  function openResetPassword(id) {
    var u = findAccount(id);
    if (!u) { toast('账号不存在或列表尚未加载'); return; }
    if (!isManageable(u)) { toast('该账号不可重置密码（只读）'); return; }
    var body = '<div id="org-reset-error" class="banner warn hidden" role="alert"></div>' +
      '<p class="muted small">为 <b>' + esc(u.name || '—') + '</b>' + (u.username ? '（' + esc(u.username) + '）' : '') + '设置新密码。留空将自动生成随机密码；新密码只在成功后显示一次。</p>' +
      '<label class="field"><span>新密码（留空自动生成）</span>' +
      '<input class="input" id="org-reset-password" type="text" autocomplete="off" maxlength="100" placeholder="至少 6 位，或留空自动生成" /></label>';
    var footer = '<button type="button" class="btn" onclick="CHAPP.closeModal()">取消</button>' +
      '<button type="button" class="btn primary" id="org-reset-submit" onclick="CH.org.confirmResetPassword(' + Number(id) + ')">确认重置</button>';
    modalOpen('重置密码 · ' + (u.name || ''), body, footer);
  }
  async function confirmResetPassword(id) {
    var a = state.accounts;
    var u = findAccount(id);
    if (!u || !isManageable(u) || a.busy[id]) { return; }
    var input = q('#org-reset-password');
    var pwd = input ? String(input.value || '') : '';
    var errEl = q('#org-reset-error');
    if (pwd && pwd.length < 6) {
      if (errEl) { errEl.textContent = '新密码至少 6 位，或留空自动生成'; errEl.classList.remove('hidden'); }
      return;
    }
    a.busy[id] = true;
    var btn = q('#org-reset-submit');
    if (btn) { btn.disabled = true; btn.textContent = '重置中…'; }
    if (errEl) { errEl.classList.add('hidden'); }
    var generated = pwd || genPassword();
    try {
      var res = await API.updateAdminUser(Number(id), { password: generated });
      delete a.busy[id];
      var shown = (res && res.initial_password) ? res.initial_password : generated;
      showCredentialModal('密码重置成功', { name: (res && res.name) || u.name, username: (res && res.username) || u.username }, shown);
      toast('密码已重置');
      loadAccounts();
    } catch (e) {
      delete a.busy[id];
      var msg = (e && e.message) || '重置失败';
      if (errEl) { errEl.textContent = msg; errEl.classList.remove('hidden'); }
      if (btn) { btn.disabled = false; btn.textContent = '确认重置'; }
      toast(msg);
    }
  }

  // ---------------- 操作记录（审计留痕） ----------------
  var AUDIT_ACTION_LABELS = {
    login: '登录', logout: '退出登录',
    'user.create': '新增账号', 'user.update': '修改账号', 'user.delete': '删除账号',
    'user.password.reset': '重置密码', 'user.reset_password': '重置密码',
    'config.thresholds.update': '更新阈值配置', 'config.providers.update': '更新模型提供方',
    'config.audit.update': '更新日志设置', 'config.audit.maintenance': '执行日志归档清理',
    'audit.settings.update': '修改审计策略', 'audit.maintenance': '审计归档/清理维护',
    'hazard.create': '上报隐患', 'hazard.accept': '接单', 'hazard.submit': '提交整改',
    'hazard.review': '验收事件', 'hazard.dispatch': '人工派单', 'hazard.return': '退回补充',
    'hazard.resubmit': '重新上报', 'hazard.withdraw': '撤回上报', 'hazard.priority': '调整优先级',
    'hazard.comment': '补充说明', 'hazard.supervise': '督办提醒', 'hazard.supervise_remind': '超时自动督办提醒',
    'review.request': '发起复核', 'review.decide': '复核处理',
    'accountability.request': '申请问责', 'accountability.decide': '问责确认/否决',
    'notification.read': '标记消息已读', 'notification.hazard_read': '按事件标记消息已读',
    'assistant.execute': '助手执行写操作', 'risk_alert.push': '推送风险预警',
    'http.post': '写接口调用（POST）', 'http.put': '写接口调用（PUT）',
    'http.patch': '写接口调用（PATCH）', 'http.delete': '写接口调用（DELETE）'
  };
  var AUDIT_CAT_LABELS = {
    auth: '登录认证', user: '账号管理', config: '系统配置', hazard: '事件流转', review: '复核',
    accountability: '督办问责', notification: '消息', assistant: 'AI 助手', risk: '风险预警', system: '系统操作',
    // 兼容旧后端 / 本地模拟：
    account: '账号管理', login: '登录认证', supervision: '督办问责'
  };
  var CAT_COLORS = {
    user: 'var(--primary)', account: 'var(--primary)', auth: 'var(--ok)', login: 'var(--ok)',
    config: 'var(--cyan)', hazard: 'var(--warn)', review: 'var(--purple)',
    accountability: 'var(--high)', supervision: 'var(--high)', notification: 'var(--text3)',
    assistant: 'var(--purple)', risk: 'var(--high)', system: 'var(--text3)'
  };
  var CAT_PALETTE = ['var(--primary)', 'var(--ok)', 'var(--warn)', 'var(--purple)', 'var(--cyan)', 'var(--high)'];
  var DEFAULT_CATEGORIES = [
    ['auth', '登录认证'], ['user', '账号管理'], ['config', '系统配置'], ['hazard', '事件流转'],
    ['review', '复核'], ['accountability', '督办问责'], ['notification', '消息'],
    ['assistant', 'AI 助手'], ['risk', '风险预警'], ['system', '系统操作']
  ];
  var DETAIL_LABELS = {
    username: '登录账号', name: '姓名', role: '账号角色', dept: '部门', title: '职务', org: '单位', status: '状态',
    is_super: '超级管理员', is_admin: '管理员', is_supervisor: '部门主管', is_reviewer: '复核员',
    manager_id: '直接主管', fields: '修改字段', reason: '原因', note: '说明', remark: '备注', decision: '决定',
    approve: '审核结果', priority: '优先级', assignee_id: '处置人', department: '责任部门', deadline_hours: '处置时限',
    rule_matched: '匹配规则', code: '事件编号', comment: '补充说明', target_user_id: '督办对象',
    request_accountability: '同时申请问责', accountability_reason: '问责原因', days: '统计天数',
    severity: '隐患等级', category: '隐患类别', auto: '自动派单', image_count: '照片数',
    duplicate_of: '合并至事件', merged_into_id: '合并主事件', review_id: '复核记录',
    sessions_revoked: '注销会话数', title: '标题', value: '值',
    password: '密码', old: '原值', new: '新值', field: '字段', query: '查询条件', count: '数量', mode: '模式'
  };
  var FIELD_LABELS = {
    name: '姓名', role: '账号类型', dept: '部门', title: '职务', username: '登录账号',
    password: '密码', password_hash: '密码', is_super: '超级管理员', is_admin: '管理员',
    is_supervisor: '部门主管', is_reviewer: '复核员', manager_id: '直接主管', org: '单位', status: '状态',
    enabled: '启用留痕', record_categories: '记录类别', detail_level: '详细程度',
    retention: '留存策略', archive: '归档策略', settings: '日志设置'
  };
  var ROLE_VALUE_LABEL = { reporter: '上报人', agent: '处置人', admin: '管理员' };
  var STATUS_VALUE_LABEL = { active: '启用', disabled: '停用' };
  var PRIORITY_VALUE_LABEL = { urgent: '紧急', high: '高', normal: '普通', low: '低' };

  function localActionLabel(action) { return AUDIT_ACTION_LABELS[action] || ''; }
  function localCategoryLabel(cat) { return AUDIT_CAT_LABELS[cat] || cat || '其他'; }
  function catColor(cat) {
    if (!cat) { return 'var(--text3)'; }
    if (CAT_COLORS[cat]) { return CAT_COLORS[cat]; }
    var h = 0;
    for (var i = 0; i < cat.length; i++) { h = ((h * 31) + cat.charCodeAt(i)) % 997; }
    return CAT_PALETTE[h % CAT_PALETTE.length];
  }
  function findActor(id) {
    if (id === null || id === undefined || id === '') { return null; }
    var opts = state.audit && state.audit.options;
    var actors = (opts && opts.actors) || [];
    for (var i = 0; i < actors.length; i++) {
      if (String(actors[i].id) === String(id)) { return actors[i]; }
    }
    return null;
  }
  function findHazard(id) {
    if (id === null || id === undefined || id === '') { return null; }
    var opts = state.audit && state.audit.options;
    var hazards = (opts && opts.hazards) || [];
    for (var i = 0; i < hazards.length; i++) {
      if (String(hazards[i].id) === String(id)) { return hazards[i]; }
    }
    return null;
  }
  function findUserLoose(id) {
    var actor = findActor(id);
    if (actor) { return { name: actor.name || ('#' + id), username: actor.username || '', dept: actor.dept || '' }; }
    var u = findAccount(id);
    if (u) { return { name: u.name || ('#' + id), username: u.username || '', dept: u.dept || '' }; }
    return null;
  }
  function normalizeAuditCategories(list) {
    var out = [];
    (Array.isArray(list) ? list : []).forEach(function (c) {
      if (!c) { return; }
      var key;
      var label;
      if (typeof c === 'string') { key = c; label = localCategoryLabel(c); }
      else {
        key = c.key != null ? c.key : (c.value != null ? c.value : c.category);
        if (key === undefined || key === null || key === '') { return; }
        label = c.label || c.name || localCategoryLabel(key);
      }
      key = String(key);
      if (!out.some(function (x) { return x.key === key; })) { out.push({ key: key, label: String(label) }); }
    });
    return out;
  }
  function normalizeAuditOptions(raw) {
    raw = raw || {};
    function arr(v) { return Array.isArray(v) ? v : []; }
    var actors = arr(raw.actors).filter(function (x) { return x && x.id !== undefined && x.id !== null; }).map(function (x) {
      return {
        id: x.id, name: x.name || '', username: x.username || '', dept: x.dept || '',
        account_level: x.account_level || ''
      };
    });
    var hazards = arr(raw.hazards).filter(function (x) { return x && x.id !== undefined && x.id !== null; }).map(function (x) {
      return { id: x.id, code: x.code || '', title: x.title || '' };
    });
    var actions = arr(raw.actions).map(function (x) {
      if (typeof x === 'string') { return { action: x, label: localActionLabel(x) || x, category: '', count: 0 }; }
      return {
        action: x.action || x.key || '', label: x.label || localActionLabel(x.action || x.key) || (x.action || x.key || ''),
        category: x.category || '', count: Number(x.count) || 0
      };
    });
    var categories = normalizeAuditCategories(raw.categories);
    return { actors: actors, hazards: hazards, actions: actions, categories: categories };
  }
  function auditCategories(opts) {
    var out = normalizeAuditCategories(opts && opts.categories);
    if (!out.length && opts && opts.actions && opts.actions.length) {
      opts.actions.forEach(function (a) {
        if (a.category && !out.some(function (x) { return x.key === a.category; })) {
          out.push({ key: a.category, label: localCategoryLabel(a.category) });
        }
      });
    }
    if (!out.length) { out = DEFAULT_CATEGORIES.map(function (c) { return { key: c[0], label: c[1] }; }); }
    return out;
  }
  function actorOptionLabel(x) {
    var parts = [];
    if (x.name) { parts.push(x.name); }
    if (x.username) { parts.push(x.username); }
    if (x.dept) { parts.push(x.dept); }
    var text = parts.join(' · ') || ('#' + x.id);
    if (x.account_level && LEVEL_LABELS[x.account_level]) { text += '（' + LEVEL_LABELS[x.account_level] + '）'; }
    return text;
  }
  function hazardOptionLabel(h) {
    return (h.code || ('#' + h.id)) + (h.title ? ' · ' + h.title : '');
  }

  function initAudit() {
    var a = state.audit;
    if (a.qTimer) { clearTimeout(a.qTimer); a.qTimer = null; }
    a.seq++;
    a.optionsSeq++;
    a.options = null;
    a.optionsStatus = 'idle';
    a.optionsError = '';
    a.mode = 'all';
    a.actorId = '';
    a.hazardId = '';
    a.q = '';
    a.category = '';
    a.dateFrom = '';
    a.dateTo = '';
    a.offset = 0;
    a.items = [];
    a.total = 0;
    a.scope = null;
    a.status = 'idle';
    a.error = '';
  }
  function auditHeaderText() {
    var p = perm();
    var me = currentUser();
    if (p.is_super || p.is_admin || isSuper(me) || isAdminFlag(me)) {
      return '全部账号的操作记录：可按用户或按事件查看，并叠加关键词、动作类别与时间筛选。';
    }
    return '本人及本部门员工的操作记录：可按用户或按事件查看，并叠加关键词、动作类别与时间筛选。';
  }
  function paintAuditSkeleton(v) {
    v.innerHTML = '<div class="adm-view org-view org-audit">' +
      '<div class="org-audit-head"><p class="org-lead">' + esc(auditHeaderText()) + '</p>' +
        (isAuditSettingsOperator()
          ? '<button type="button" class="btn org-settings-btn" id="org-audit-settings-btn" onclick="CH.org.openAuditSettings()">日志设置</button>'
          : '') +
      '</div>' +
      '<div class="adm-card org-audit-filters">' +
        '<div class="org-audit-bar">' +
          '<div id="org-audit-modes" class="adm-seg org-modes" role="tablist" aria-label="查看方式"></div>' +
          '<div class="org-audit-mode-fields">' +
            '<label class="org-inline-field" id="org-audit-actor-field"><span>账号</span><select class="input org-audit-select" id="org-audit-actor" onchange="CH.org.setAuditActor(this.value)"></select></label>' +
            '<label class="org-inline-field" id="org-audit-hazard-field"><span>事件</span><select class="input org-audit-select" id="org-audit-hazard" onchange="CH.org.setAuditHazard(this.value)"></select></label>' +
          '</div>' +
        '</div>' +
        '<p id="org-audit-mode-hint" class="org-hint org-mode-hint"></p>' +
        '<div class="org-filter-grid">' +
          '<label class="field org-field"><span>关键词</span><input class="input" id="org-audit-q" type="search" autocomplete="off" placeholder="账号 / 动作 / 对象 / 详情" value="" oninput="CH.org.setAuditQuery(this.value)" onkeydown="if(event.key===\'Enter\'){event.preventDefault();CH.org.applyAuditQuery();}" /></label>' +
          '<label class="field org-field"><span>动作类别</span><select id="org-audit-category" onchange="CH.org.setAuditCategory(this.value)"></select></label>' +
          '<label class="field org-field"><span>开始日期</span><input class="input" id="org-audit-from" type="date" onchange="CH.org.setAuditDate(\'from\',this.value)" /></label>' +
          '<label class="field org-field"><span>结束日期</span><input class="input" id="org-audit-to" type="date" onchange="CH.org.setAuditDate(\'to\',this.value)" /></label>' +
        '</div>' +
        '<div class="org-filter-actions">' +
          '<button type="button" class="btn primary" onclick="CH.org.applyAuditQuery()">查询</button>' +
          '<button type="button" class="btn" onclick="CH.org.resetAuditFilters()">重置筛选</button>' +
          '<span id="org-audit-options-msg" class="org-options-msg"></span>' +
        '</div>' +
      '</div>' +
      '<div id="org-audit-result" class="org-audit-result"></div>' +
      '</div>';
  }
  function syncAuditFilterControls(force) {
    var a = state.audit;
    var modes = q('#org-audit-modes');
    if (modes) {
      var defs = [['all', '全部记录'], ['user', '按用户'], ['hazard', '按事件']];
      modes.innerHTML = defs.map(function (d) {
        var active = a.mode === d[0];
        return '<button type="button" class="adm-seg-item' + (active ? ' active' : '') + '" role="tab" aria-selected="' + active + '" onclick="CH.org.setAuditMode(\'' + d[0] + '\')">' + d[1] + '</button>';
      }).join('');
    }
    var opts = a.options || { actors: [], hazards: [], categories: [] };
    var actorField = q('#org-audit-actor-field');
    var actorSel = q('#org-audit-actor');
    if (actorField) { actorField.classList.toggle('hidden', a.mode !== 'user'); }
    if (actorSel) {
      var actorHtml = '<option value="">请选择账号</option>';
      (opts.actors || []).forEach(function (x) {
        var id = String(x.id);
        actorHtml += '<option value="' + esc(id) + '"' + (String(a.actorId) === id ? ' selected' : '') + '>' + esc(actorOptionLabel(x)) + '</option>';
      });
      actorSel.innerHTML = actorHtml;
      if (a.actorId) { actorSel.value = String(a.actorId); }
      actorSel.disabled = !(opts.actors || []).length && a.optionsStatus !== 'ready';
    }
    var hazardField = q('#org-audit-hazard-field');
    var hazardSel = q('#org-audit-hazard');
    if (hazardField) { hazardField.classList.toggle('hidden', a.mode !== 'hazard'); }
    if (hazardSel) {
      var hazardHtml = '<option value="">请选择事件</option>';
      (opts.hazards || []).forEach(function (h) {
        var id = String(h.id);
        hazardHtml += '<option value="' + esc(id) + '"' + (String(a.hazardId) === id ? ' selected' : '') + '>' + esc(hazardOptionLabel(h)) + '</option>';
      });
      hazardSel.innerHTML = hazardHtml;
      if (a.hazardId) { hazardSel.value = String(a.hazardId); }
      hazardSel.disabled = !(opts.hazards || []).length && a.optionsStatus !== 'ready';
    }
    var hint = q('#org-audit-mode-hint');
    if (hint) {
      hint.textContent = a.mode === 'all'
        ? '全部记录：查看权限范围内的全部操作记录；按用户与按事件两种查看方式互斥，可叠加下方筛选。'
        : (a.mode === 'user'
          ? '按用户：仅查看所选账号的操作记录（与按事件互斥）；可叠加关键词、动作类别与时间范围。'
          : '按事件：仅查看该事件关联的操作记录（与按用户互斥）；可叠加关键词、动作类别与时间范围。');
    }
    var catSel = q('#org-audit-category');
    if (catSel) {
      var cats = auditCategories(opts);
      var catHtml = '<option value="">全部类别</option>';
      cats.forEach(function (c) {
        catHtml += '<option value="' + esc(c.key) + '"' + (a.category === c.key ? ' selected' : '') + '>' + esc(c.label) + '</option>';
      });
      if (a.category && !cats.some(function (c) { return c.key === a.category; })) {
        catHtml += '<option value="' + esc(a.category) + '" selected>' + esc(localCategoryLabel(a.category)) + '</option>';
      }
      catSel.innerHTML = catHtml;
      if (a.category) { catSel.value = a.category; }
    }
    var qEl = q('#org-audit-q');
    if (qEl && (force || document.activeElement !== qEl)) { qEl.value = a.q; }
    var fromEl = q('#org-audit-from');
    if (fromEl && (force || document.activeElement !== fromEl)) { fromEl.value = a.dateFrom; }
    var toEl = q('#org-audit-to');
    if (toEl && (force || document.activeElement !== toEl)) { toEl.value = a.dateTo; }
    var msg = q('#org-audit-options-msg');
    if (msg) {
      if (a.optionsStatus === 'loading') { msg.textContent = '筛选项加载中…'; }
      else if (a.optionsStatus === 'error') {
        msg.innerHTML = '<span class="org-err-text">筛选项加载失败：' + esc(a.optionsError || '请重试') + '</span>' +
          '<button type="button" class="btn small" onclick="CH.org.retryAuditOptions()">重试</button>';
      } else { msg.textContent = ''; }
    }
  }
  async function loadAuditOptions() {
    if (state.tab !== 'audit') { return; }
    var a = state.audit;
    var v = viewOf('page-audit');
    if (!v) { return; }
    var seq = ++a.optionsSeq;
    a.optionsStatus = 'loading';
    a.optionsError = '';
    syncAuditFilterControls();
    try {
      var raw = await API.auditOptions();
      if (seq !== a.optionsSeq || state.tab !== 'audit' || !v.isConnected || !v.classList.contains('page-audit')) { return; }
      a.options = normalizeAuditOptions(raw);
      a.optionsStatus = 'ready';
    } catch (e) {
      if (seq !== a.optionsSeq || state.tab !== 'audit' || !v.isConnected || !v.classList.contains('page-audit')) { return; }
      a.options = a.options || { actors: [], hazards: [], actions: [], categories: [] };
      a.optionsStatus = 'error';
      a.optionsError = (e && e.message) || '加载失败';
    }
    syncAuditFilterControls();
    if (a.mode === 'user') {
      if (!a.actorId) {
        var def = defaultAuditActorId();
        if (def) { a.actorId = def; syncAuditFilterControls(); loadAudit(true); }
        else { a.seq++; a.status = 'prompt'; a.items = []; a.total = 0; a.scope = null; paintAuditResult(); }
      } else if (a.status === 'prompt' || a.status === 'idle') {
        loadAudit(true);
      }
    } else if (a.mode === 'hazard' && a.hazardId && (a.status === 'prompt' || a.status === 'idle')) {
      loadAudit(true);
    }
  }
  function defaultAuditActorId() {
    var opts = state.audit.options;
    var actors = (opts && opts.actors) || [];
    if (!actors.length) { return ''; }
    var me = currentUser();
    var mid = String(me.id || '');
    for (var i = 0; i < actors.length; i++) {
      if (String(actors[i].id) === mid) { return String(actors[i].id); }
    }
    return String(actors[0].id);
  }
  function setAuditMode(mode) {
    if (['all', 'user', 'hazard'].indexOf(mode) < 0) { mode = 'all'; }
    var a = state.audit;
    a.mode = mode;
    a.offset = 0;
    a.error = '';
    if (mode === 'all') { a.actorId = ''; a.hazardId = ''; }
    else if (mode === 'user') {
      a.hazardId = '';
      if (!a.actorId) { a.actorId = defaultAuditActorId(); }
    } else {
      a.actorId = '';
      a.hazardId = '';
    }
    if (mode !== 'all' && a.optionsStatus !== 'ready' && a.optionsStatus !== 'loading') { loadAuditOptions(); }
    syncAuditFilterControls();
    if (mode === 'all' || (mode === 'user' && a.actorId) || (mode === 'hazard' && a.hazardId)) { loadAudit(true); }
    else {
      a.seq++;
      a.status = 'prompt';
      a.items = [];
      a.total = 0;
      a.scope = null;
      paintAuditResult();
    }
  }
  function setAuditActor(val) {
    var a = state.audit;
    a.actorId = val ? String(val) : '';
    a.offset = 0;
    if (a.mode !== 'user') { return; }
    if (a.actorId) { loadAudit(true); }
    else { a.seq++; a.status = 'prompt'; a.items = []; a.total = 0; a.scope = null; paintAuditResult(); }
  }
  function setAuditHazard(val) {
    var a = state.audit;
    a.hazardId = val ? String(val) : '';
    a.offset = 0;
    if (a.mode !== 'hazard') { return; }
    if (a.hazardId) { loadAudit(true); }
    else { a.seq++; a.status = 'prompt'; a.items = []; a.total = 0; a.scope = null; paintAuditResult(); }
  }
  function setAuditCategory(val) {
    state.audit.category = val ? String(val) : '';
    loadAudit(true);
  }
  function setAuditDate(which, val) {
    var a = state.audit;
    if (which === 'from') { a.dateFrom = val || ''; } else { a.dateTo = val || ''; }
    loadAudit(true);
  }
  function setAuditQuery(val) {
    var a = state.audit;
    a.q = String(val == null ? '' : val);
    if (a.qTimer) { clearTimeout(a.qTimer); }
    a.qTimer = setTimeout(function () {
      a.qTimer = null;
      if (state.tab === 'audit') { loadAudit(true); }
    }, 350);
  }
  function applyAuditQuery() {
    var a = state.audit;
    if (a.qTimer) { clearTimeout(a.qTimer); a.qTimer = null; }
    loadAudit(true);
  }
  function resetAuditFilters() {
    var a = state.audit;
    if (a.qTimer) { clearTimeout(a.qTimer); a.qTimer = null; }
    a.mode = 'all';
    a.actorId = '';
    a.hazardId = '';
    a.q = '';
    a.category = '';
    a.dateFrom = '';
    a.dateTo = '';
    a.offset = 0;
    a.error = '';
    a.scope = null;
    syncAuditFilterControls(true);
    loadAudit(true);
  }
  function auditPage(delta) {
    var a = state.audit;
    if (a.status !== 'ready') { return; }
    var limit = a.limit || 20;
    var total = a.total || 0;
    var pages = Math.max(1, Math.ceil(total / limit));
    var page = Math.floor((a.offset || 0) / limit) + 1;
    var next = page + delta;
    if (next < 1 || next > pages) { return; }
    a.offset = (next - 1) * limit;
    loadAudit(false);
  }
  async function loadAudit(resetOffset) {
    if (state.tab !== 'audit') { return; }
    var a = state.audit;
    var v = viewOf('page-audit');
    if (!v) { return; }
    if (resetOffset) { a.offset = 0; }
    var seq = ++a.seq;
    if (a.qTimer) { clearTimeout(a.qTimer); a.qTimer = null; }
    if (a.mode === 'user' && !a.actorId) {
      a.status = 'prompt'; a.error = ''; a.items = []; a.total = 0; a.scope = null;
      paintAuditResult();
      return;
    }
    if (a.mode === 'hazard' && !a.hazardId) {
      a.status = 'prompt'; a.error = ''; a.items = []; a.total = 0; a.scope = null;
      paintAuditResult();
      return;
    }
    if (a.dateFrom && a.dateTo && a.dateFrom > a.dateTo) {
      a.status = 'error'; a.error = '开始日期不能晚于结束日期'; a.items = []; a.total = 0; a.scope = null;
      paintAuditResult();
      return;
    }
    a.status = 'loading';
    a.error = '';
    paintAuditResult();
    var params = { limit: a.limit || 20, offset: a.offset || 0 };
    if (a.mode === 'user') { params.actor_id = a.actorId; }
    if (a.mode === 'hazard') { params.hazard_id = a.hazardId; }
    if (String(a.q || '').trim()) { params.q = String(a.q).trim(); }
    if (a.category) { params.category = a.category; }
    if (a.dateFrom) { params.date_from = a.dateFrom; }
    if (a.dateTo) { params.date_to = a.dateTo; }
    try {
      var res = await API.auditSearch(params);
      if (seq !== a.seq || state.tab !== 'audit' || !v.isConnected || !v.classList.contains('page-audit')) { return; }
      res = res || {};
      a.items = Array.isArray(res.items) ? res.items : [];
      a.total = Number(res.total) || 0;
      a.limit = Number(res.limit) > 0 ? Number(res.limit) : (params.limit || 20);
      a.offset = (res.offset !== undefined && res.offset !== null && !isNaN(Number(res.offset))) ? Number(res.offset) : (params.offset || 0);
      a.scope = res.scope || null;
      a.status = 'ready';
      paintAuditResult();
    } catch (e) {
      if (seq !== a.seq || state.tab !== 'audit' || !v.isConnected || !v.classList.contains('page-audit')) { return; }
      a.status = 'error';
      a.error = (e && e.message) || '加载失败';
      a.items = [];
      a.total = 0;
      a.scope = null;
      paintAuditResult();
    }
  }
  function auditScopeText() {
    var s = state.audit.scope;
    if (s && typeof s === 'object') {
      var mode = s.mode || s.scope || s.type || '';
      if (mode === 'all' || mode === 'all_accounts' || mode === 'global') { return '全部账号'; }
      if (mode === 'department' || mode === 'dept') { return '本人及本部门员工'; }
      if (mode === 'self' || mode === 'own') { return '仅本人'; }
    } else if (typeof s === 'string' && s) {
      if (s === 'all' || s === 'all_accounts' || s === 'global') { return '全部账号'; }
      if (s === 'department' || s === 'dept') { return '本人及本部门员工'; }
      if (s === 'self' || s === 'own') { return '仅本人'; }
    }
    var p = perm();
    return (p.is_super || p.is_admin || p.can_view_all_audit) ? '全部账号' : '本人及本部门员工';
  }
  function auditActorCardHtml() {
    var a = state.audit;
    if (!a.actorId) { return ''; }
    var actor = findActor(a.actorId);
    if (!actor) {
      if (a.optionsStatus === 'loading') { return ''; }
      return '<div class="org-audit-pick"><div class="org-audit-pick-main"><div class="org-audit-pick-title"><b>账号 #' + esc(a.actorId) + '</b></div>' +
        '<div class="org-member-sub">仅显示该账号的操作记录</div></div></div>';
    }
    return '<div class="org-audit-pick"><span class="org-avatar" aria-hidden="true">' + esc(initial(actor.name)) + '</span>' +
      '<div class="org-audit-pick-main"><div class="org-audit-pick-title"><b>' + esc(actor.name || '—') + '</b>' +
        (actor.username ? '<span class="org-username">@' + esc(actor.username) + '</span>' : '') +
        (actor.account_level && LEVEL_LABELS[actor.account_level] ? '<span class="badge org-kind">' + esc(LEVEL_LABELS[actor.account_level]) + '</span>' : '') +
      '</div><div class="org-member-sub"><span>' + esc(actor.dept || '未分组') + '</span><span class="org-sep">·</span><span>仅显示该账号的操作记录</span></div></div></div>';
  }
  function auditHazardCardHtml() {
    var a = state.audit;
    if (!a.hazardId) { return ''; }
    var h = findHazard(a.hazardId);
    if (!h) {
      return '<div class="org-audit-pick"><div class="org-audit-pick-main"><div class="org-audit-pick-title"><b>事件 #' + esc(a.hazardId) + '</b></div>' +
        '<div class="org-member-sub">仅显示该事件关联的操作记录</div></div></div>';
    }
    return '<div class="org-audit-pick"><div class="org-audit-pick-main"><div class="org-audit-pick-title">' +
      '<span class="tag org-hazard-code">' + esc(h.code || ('#' + h.id)) + '</span><b>' + esc(h.title || '未命名事件') + '</b></div>' +
      '<div class="org-member-sub">仅显示该事件关联的操作记录</div></div>' +
      '<button type="button" class="btn small" onclick="CHAPP.openDetail(' + Number(h.id) + ')">查看事件</button></div>';
  }
  function isScalar(v) {
    return v === null || v === undefined || typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean';
  }
  function fmtDetailValue(key, value, action) {
    if (key === 'role') { return ROLE_VALUE_LABEL[value] || String(value); }
    if (key === 'status') { return STATUS_VALUE_LABEL[value] || String(value); }
    if (key === 'priority') { return PRIORITY_VALUE_LABEL[value] || String(value); }
    if (key === 'category' && D.CATEGORIES && hasOwn(D.CATEGORIES, value)) { return D.categoryLabel(value); }
    if (key === 'severity' && D.SEVERITIES && hasOwn(D.SEVERITIES, value)) { return D.severityLabel(value); }
    if (key === 'duplicate_of' || key === 'merged_into_id' || key === 'review_id') { return '#' + value; }
    if (key === 'approve' || key === 'decision') {
      var act = String(action || '');
      if (value === true || value === 'true' || value === 1 || value === '1') {
        if (act.indexOf('review') === 0) { return '通过'; }
        if (act.indexOf('accountability') === 0) { return '同意'; }
        return '是';
      }
      if (value === false || value === 'false' || value === 0 || value === '0') {
        if (act.indexOf('review') === 0) { return '驳回'; }
        if (act.indexOf('accountability') === 0) { return '否决'; }
        return '否';
      }
      return String(value);
    }
    if (typeof value === 'boolean') { return value ? '是' : '否'; }
    if (key === 'deadline_hours') { return String(value) + ' 小时'; }
    if (key === 'manager_id' || key === 'assignee_id' || key === 'target_user_id') {
      var u = findUserLoose(value);
      return u ? (u.name + '（#' + value + '）') : ('#' + value);
    }
    if (key === 'hazard_id') {
      var h = findHazard(value);
      return h ? ((h.code ? h.code + ' ' : '') + (h.title || '')) : ('#' + value);
    }
    return String(value);
  }
  function auditDetailInfo(detail, action) {
    if (detail === null || detail === undefined || detail === '') { return { text: '', raw: false }; }
    var val = detail;
    if (typeof val === 'string') {
      var s = val.trim();
      if (!s) { return { text: '', raw: false }; }
      if (s.charAt(0) === '{' || s.charAt(0) === '[') {
        try { val = JSON.parse(s); } catch (e) { return { text: s, raw: false }; }
      } else { return { text: s, raw: false }; }
    }
    if (Array.isArray(val)) {
      if (!val.length) { return { text: '', raw: false }; }
      if (val.every(isScalar)) { return { text: val.map(function (x) { return String(x); }).join('、'), raw: false }; }
      return { text: '', raw: true };
    }
    if (typeof val !== 'object') { return { text: String(val), raw: false }; }
    var keys = Object.keys(val);
    if (!keys.length) { return { text: '', raw: false }; }
    var parts = [];
    var raw = false;
    keys.forEach(function (k) {
      var v = val[k];
      if (v === null || v === undefined || v === '') { return; }
      if (k === 'fields') {
        if (Array.isArray(v)) {
          var names = v.map(function (f) { return FIELD_LABELS[f] || String(f); });
          if (names.length) { parts.push('修改字段：' + names.join('、')); }
        } else if (isScalar(v)) { parts.push('修改字段：' + String(v)); }
        else { raw = true; }
        return;
      }
      if (k === 'password' || k === 'password_hash' || k === 'initial_password') {
        parts.push((DETAIL_LABELS[k] || '密码') + '：已设置（不显示）');
        return;
      }
      if (Array.isArray(v)) {
        if (!v.length) { return; }
        if (v.every(isScalar)) {
          parts.push((DETAIL_LABELS[k] || k) + '：' + v.map(function (x) { return fmtDetailValue(k, x, action); }).join('、'));
        } else { raw = true; }
        return;
      }
      if (v && typeof v === 'object') { raw = true; return; }
      if (typeof v === 'boolean' && /^is_/.test(k)) {
        if (v) { parts.push(DETAIL_LABELS[k] || k); }
        return;
      }
      if (!hasOwn(DETAIL_LABELS, k)) { raw = true; return; }
      parts.push(DETAIL_LABELS[k] + '：' + fmtDetailValue(k, v, action));
    });
    var text = parts.join('；');
    if (!text && raw) { text = '包含结构化详情，可展开查看'; }
    return { text: text, raw: raw };
  }
  function redactDetail(v) {
    if (Array.isArray(v)) { return v.map(redactDetail); }
    if (v && typeof v === 'object') {
      var o = {};
      Object.keys(v).forEach(function (k) {
        o[k] = /password/i.test(k) ? '***' : redactDetail(v[k]);
      });
      return o;
    }
    return v;
  }
  function targetTypeLabel(type) {
    if (type === 'user') { return '账号'; }
    if (type === 'hazard') { return '事件'; }
    if (type === 'config') { return '配置'; }
    if (type === 'accountability') { return '问责'; }
    if (type === 'risk_alert') { return '预警'; }
    return type || '对象';
  }
  function auditTargetHtml(item) {
    var type = item.target_type || '';
    var tid = item.target_id;
    var label = item.target_label || '';
    var hid = item.hazard_id;
    var hidNum = (hid !== null && hid !== undefined && hid !== '' && !isNaN(Number(hid))) ? Number(hid) : 0;
    if (type === 'hazard' || hidNum) {
      var hinfo = hidNum ? findHazard(hidNum) : null;
      var htext = label || (hinfo ? ((hinfo.code ? hinfo.code + ' · ' : '') + (hinfo.title || '')) : (hidNum ? ('事件 #' + hidNum) : ''));
      if (!htext) { return ''; }
      var out = '<span class="org-target-kind">事件</span><span class="org-target-text">' + esc(htext) + '</span>';
      if (hidNum) { out += '<button type="button" class="org-link-btn" onclick="CHAPP.openDetail(' + hidNum + ')">查看事件</button>'; }
      return out;
    }
    if (type === 'user') {
      var utext = label || (tid !== null && tid !== undefined ? ('账号 #' + tid) : '');
      return utext ? '<span class="org-target-kind">账号</span><span class="org-target-text">' + esc(utext) + '</span>' : '';
    }
    if (label) {
      return '<span class="org-target-kind">' + esc(targetTypeLabel(type)) + '</span><span class="org-target-text">' + esc(label) + '</span>';
    }
    if (type && tid !== null && tid !== undefined) {
      return '<span class="org-target-kind">' + esc(targetTypeLabel(type)) + '</span><span class="org-target-text">' + esc('#' + tid) + '</span>';
    }
    return '';
  }
  function auditItemHtml(item) {
    if (!item) { return ''; }
    var actor = findActor(item.actor_id) || {};
    var actorName = item.actor_name || actor.name || '系统';
    var sub = [];
    if (actor.username) { sub.push('@' + actor.username); }
    var dept = item.actor_dept || actor.dept || '';
    if (dept) { sub.push(dept); }
    if (!sub.length && (item.actor_id === null || item.actor_id === undefined)) { sub.push('系统'); }
    var actionLabel = item.action_label || localActionLabel(item.action) || item.action || '操作';
    var cat = item.category || '';
    var catLabel = item.category_label || localCategoryLabel(cat);
    var target = auditTargetHtml(item);
    var info = auditDetailInfo(item.detail, item.action);
    var detailHtml = '';
    if (info.text) { detailHtml += '<div class="org-audit-detail">' + esc(info.text) + '</div>'; }
    if (info.raw) {
      var rawText;
      try { rawText = JSON.stringify(redactDetail(item.detail), null, 2); } catch (e) { rawText = String(item.detail); }
      detailHtml += '<details class="org-audit-json"><summary>查看原始详情</summary><pre>' + esc(rawText) + '</pre></details>';
    }
    return '<article class="org-audit-item">' +
      '<div class="org-audit-time"><time datetime="' + esc(item.created_at || '') + '">' + esc(fmtDateTime(item.created_at)) + '</time></div>' +
      '<div class="org-audit-body">' +
        '<div class="org-audit-line">' +
          '<span class="org-audit-actor"><b>' + esc(actorName) + '</b>' +
            (sub.length ? '<span class="org-audit-actor-sub">' + esc(sub.join(' · ')) + '</span>' : '') +
          '</span>' +
          '<span class="org-action-badge" style="--org-act-color:' + catColor(cat) + '">' + esc(actionLabel) + '</span>' +
          '<span class="org-audit-cat">' + esc(catLabel) + '</span>' +
        '</div>' +
        (target ? '<div class="org-audit-target-line">' + target + '</div>' : '') +
        detailHtml +
      '</div></article>';
  }
  function auditPagerHtml() {
    var a = state.audit;
    var limit = a.limit || 20;
    var total = a.total || 0;
    var offset = a.offset || 0;
    var page = Math.floor(offset / limit) + 1;
    var pages = Math.max(1, Math.ceil(total / limit));
    var from = total ? (offset + 1) : 0;
    var to = offset + (a.items ? a.items.length : 0);
    if (to > total) { to = total; }
    return '<div class="org-pager">' +
      '<span class="org-pager-info">第 ' + page + ' / ' + pages + ' 页 · 显示 ' + from + '–' + to + ' · 共 ' + total + ' 条</span>' +
      '<div class="org-pager-btns">' +
        '<button type="button" class="btn small" ' + (offset <= 0 ? 'disabled' : 'onclick="CH.org.auditPage(-1)"') + '>上一页</button>' +
        '<button type="button" class="btn small" ' + (to >= total ? 'disabled' : 'onclick="CH.org.auditPage(1)"') + '>下一页</button>' +
      '</div></div>';
  }
  function paintAuditResult() {
    if (state.tab !== 'audit') { return; }
    var v = viewOf('page-audit');
    if (!v) { return; }
    var box = q('#org-audit-result');
    if (!box) { return; }
    var a = state.audit;
    var html = '<div class="org-audit-scope"><span class="org-scope-label">记录范围</span>' +
      '<span class="org-scope-value">' + esc(auditScopeText()) + '</span>';
    if (a.status === 'ready') { html += '<span class="org-audit-total">共 <b>' + a.total + '</b> 条</span>'; }
    html += '</div>';
    if (a.mode === 'user') { html += auditActorCardHtml(); }
    if (a.mode === 'hazard') { html += auditHazardCardHtml(); }
    if (a.status === 'loading') {
      html += '<div class="adm-state org-audit-state"><div class="adm-loading-dots"></div><div class="adm-state-title">加载操作记录…</div></div>';
    } else if (a.status === 'prompt') {
      var promptText;
      if (a.mode === 'user') {
        promptText = a.optionsStatus === 'error' ? '账号列表加载失败，请先重试加载筛选项。'
          : (a.optionsStatus === 'loading' ? '正在加载账号列表…' : '请选择要查看的账号。');
      } else {
        promptText = a.optionsStatus === 'error' ? '事件列表加载失败，请先重试加载筛选项。'
          : (a.optionsStatus === 'loading' ? '正在加载事件列表…' : '请选择要查看的事件。');
      }
      html += '<div class="adm-state org-audit-state"><div class="adm-state-title">' + esc(promptText) + '</div>' +
        '<div class="adm-state-sub">选择后自动查询，也可以继续叠加下方筛选条件。</div></div>';
    } else if (a.status === 'error') {
      html += '<div class="adm-state org-audit-state"><div class="adm-state-title">加载失败</div>' +
        '<div class="adm-state-sub">' + esc(a.error || '请稍后重试') + '</div>' +
        '<button type="button" class="btn primary" onclick="CH.org.retryAudit()">重新加载</button></div>';
    } else if (a.status === 'ready') {
      if (!a.items.length) {
        var emptySub = a.mode === 'user' ? '该账号在当前筛选条件下没有操作记录。'
          : (a.mode === 'hazard' ? '该事件在当前筛选条件下没有关联记录。' : '当前筛选条件下没有操作记录。');
        html += '<div class="adm-state org-audit-state"><div class="adm-state-title">暂无操作记录</div>' +
          '<div class="adm-state-sub">' + esc(emptySub) + '</div></div>';
      } else {
        html += '<div class="org-audit-list">' + a.items.map(auditItemHtml).join('') + '</div>' + auditPagerHtml();
      }
    }
    box.innerHTML = html;
  }

  // ---------------- 日志设置（仅超管） ----------------
  function isAuditSettingsOperator() {
    var p = perm();
    return !!(p.is_super && p.can_manage_config);
  }
  function settingsModalOpen() { return !!q('#org-settings-body'); }
  function boolDefault(v, fallback) {
    if (v === true || v === 1 || v === '1' || v === 'true') { return true; }
    if (v === false || v === 0 || v === '0' || v === 'false') { return false; }
    return fallback;
  }
  function numDefault(v, fallback) {
    if (v === null || v === undefined || v === '') { return fallback; }
    var n = Number(v);
    return isFinite(n) ? n : fallback;
  }
  function normalizeAuditSettings(raw) {
    raw = raw || {};
    var r = (raw.retention && typeof raw.retention === 'object') ? raw.retention : {};
    var a = (raw.archive && typeof raw.archive === 'object') ? raw.archive : {};
    return {
      enabled: boolDefault(raw.enabled, true),
      record_categories: Array.isArray(raw.record_categories) ? raw.record_categories.map(function (x) { return String(x); }) : [],
      detail_level: (raw.detail_level === 'basic' || raw.detail_level === 'standard' || raw.detail_level === 'full') ? raw.detail_level : 'standard',
      retention: {
        max_records: numDefault(r.max_records, 0),
        max_size_mb: numDefault(r.max_size_mb, 0),
        retention_days: numDefault(r.retention_days, 0),
        archive_before_delete: boolDefault(r.archive_before_delete, true)
      },
      archive: {
        enabled: boolDefault(a.enabled, true),
        dir: a.dir == null ? '' : String(a.dir),
        compress: boolDefault(a.compress, true),
        retention_days: numDefault(a.retention_days, 0)
      }
    };
  }
  function settingsCategoryLabelFallback(key) {
    for (var i = 0; i < SETTINGS_CATEGORY_FALLBACK.length; i++) {
      if (SETTINGS_CATEGORY_FALLBACK[i].key === key) { return SETTINGS_CATEGORY_FALLBACK[i].label; }
    }
    return localCategoryLabel(key);
  }
  function normalizeSettingsCategories(raw, data) {
    var list = [];
    function add(key, label) {
      if (key === null || key === undefined || key === '') { return; }
      key = String(key);
      if (list.some(function (x) { return x.key === key; })) { return; }
      list.push({ key: key, label: String(label || settingsCategoryLabelFallback(key)) });
    }
    var rawCats = (raw && Array.isArray(raw.categories)) ? raw.categories : [];
    rawCats.forEach(function (c) {
      if (!c) { return; }
      if (typeof c === 'string') { add(c, settingsCategoryLabelFallback(c)); }
      else {
        var key = c.key != null ? c.key : (c.value != null ? c.value : c.category);
        if (key != null) { add(key, c.label || c.name || settingsCategoryLabelFallback(key)); }
      }
    });
    if (!list.length) {
      SETTINGS_CATEGORY_FALLBACK.forEach(function (c) { add(c.key, c.label); });
    }
    ((data && data.record_categories) || []).forEach(function (k) {
      if (!list.some(function (x) { return x.key === String(k); })) { add(k, settingsCategoryLabelFallback(k)); }
    });
    return list;
  }
  function normalizeAuditArchives(raw) {
    var list = [];
    if (Array.isArray(raw)) { list = raw; }
    else if (raw && Array.isArray(raw.items)) { list = raw.items; }
    else if (raw && Array.isArray(raw.archives)) { list = raw.archives; }
    return list.filter(function (a) { return a && typeof a === 'object'; }).map(function (a) {
      return {
        name: a.name == null ? '' : String(a.name),
        size_bytes: numDefault(a.size_bytes, 0),
        records: (a.records === undefined || a.records === null || a.records === '') ? null : numDefault(a.records, null),
        created_at: a.created_at == null ? '' : String(a.created_at)
      };
    });
  }
  function formatBytes(n) {
    var v = Number(n);
    if (!isFinite(v) || v < 0) { return '—'; }
    if (v < 1024) { return Math.round(v) + ' B'; }
    if (v < 1024 * 1024) { return (v / 1024).toFixed(1) + ' KB'; }
    if (v < 1024 * 1024 * 1024) { return (v / 1048576).toFixed(1) + ' MB'; }
    return (v / 1073741824).toFixed(1) + ' GB';
  }
  function settingsNumberField(id, label, hint, value, min, step) {
    return '<label class="org-settings-field"><span>' + esc(label) + '</span>' +
      '<input class="input" id="' + id + '" type="number" inputmode="numeric" min="' + min + '" step="' + step + '" value="' + esc(value) + '" />' +
      '<small>' + esc(hint) + '</small></label>';
  }
  function settingsSwitch(id, checked, title, desc, extraClass) {
    return '<label class="org-switch-row' + (extraClass ? ' ' + extraClass : '') + '">' +
      '<input type="checkbox" id="' + id + '"' + (checked ? ' checked' : '') + ' />' +
      '<span><b>' + esc(title) + '</b><small>' + esc(desc) + '</small></span></label>';
  }
  function settingsFormHtml(data, cats) {
    var selected = {};
    (data.record_categories || []).forEach(function (k) { selected[k] = true; });
    var catHtml = (cats || []).map(function (c) {
      return '<label class="org-check-item"><input type="checkbox" name="org-set-cat" value="' + esc(c.key) + '"' + (selected[c.key] ? ' checked' : '') + ' />' +
        '<span>' + esc(c.label) + '</span></label>';
    }).join('');
    var levelHtml = DETAIL_LEVELS.map(function (l) {
      return '<option value="' + l[0] + '"' + (data.detail_level === l[0] ? ' selected' : '') + '>' + l[1] + '</option>';
    }).join('');
    return '<div class="banner info org-settings-note">仅超级管理员可修改日志记录、留存与归档策略；任何记录级别都不会保存密码、令牌等敏感信息。登录退出、账号增改删、配置与日志策略变更属于安全操作，始终留痕。</div>' +
      '<section class="org-settings-section"><h3 class="org-settings-title">① 记录内容</h3>' +
        settingsSwitch('org-set-enabled', data.enabled, '启用操作留痕', '关闭后不再记录普通操作日志；已有日志仍保留，安全操作继续留痕。') +
        '<div class="org-settings-sub"><div class="org-settings-label">记录类别</div>' +
          '<div class="org-check-grid">' + catHtml + '</div>' +
          '<p class="org-hint">按需勾选 / 取消各类操作日志；登录退出、账号增改删、配置与日志策略变更始终留痕。</p>' +
        '</div>' +
        '<label class="org-settings-field"><span>记录详细程度</span>' +
          '<select class="input" id="org-set-detail">' + levelHtml + '</select>' +
          '<small>精简 / 标准 / 完整只影响详情丰富度；任何级别都不保存密码、令牌。</small>' +
        '</label>' +
      '</section>' +
      '<section class="org-settings-section"><h3 class="org-settings-title">② 留存大小</h3>' +
        '<div class="org-settings-grid">' +
          settingsNumberField('org-set-max-records', '最大记录数', '0 表示不限制', data.retention.max_records, 0, 100) +
          settingsNumberField('org-set-max-size', '最大容量（MB）', '0 表示不限制', data.retention.max_size_mb, 0, 1) +
          settingsNumberField('org-set-retention-days', '保留天数', '0 表示不限制', data.retention.retention_days, 0, 1) +
        '</div>' +
        settingsSwitch('org-set-archive-before', data.retention.archive_before_delete, '清理前先归档', '清理超出留存限制的日志前，优先生成归档文件。') +
      '</section>' +
      '<section class="org-settings-section"><h3 class="org-settings-title">③ 归档</h3>' +
        settingsSwitch('org-set-archive-enabled', data.archive.enabled, '启用自动归档', '按留存策略自动归档历史操作日志。') +
        '<label class="org-settings-field"><span>归档目录</span>' +
          '<input class="input" id="org-set-archive-dir" maxlength="200" autocomplete="off" value="' + esc(data.archive.dir) + '" placeholder="如 audit-archive" />' +
          '<small>相对数据目录的路径，禁止绝对路径和 ..</small>' +
        '</label>' +
        '<div class="org-settings-grid">' +
          settingsSwitch('org-set-archive-compress', data.archive.compress, 'gzip 压缩', '归档文件使用 gzip 压缩保存。', 'org-switch-inline') +
          settingsNumberField('org-set-archive-days', '归档保留天数', '0 表示不限制', data.archive.retention_days, 0, 1) +
        '</div>' +
      '</section>' +
      '<section class="org-settings-section"><h3 class="org-settings-title">④ 归档文件与手动维护</h3>' +
        '<div class="org-settings-maint-row">' +
          '<button type="button" class="btn danger" id="org-maint-btn" onclick="CH.org.askAuditMaintenance()">立即归档并清理</button>' +
          '<span class="org-hint">立即按已保存的留存策略归档并清理历史日志。</span>' +
        '</div>' +
        '<div id="org-maint-confirm" class="org-confirm hidden">' +
          '<p>确认立即执行归档并清理？该操作按当前已保存的留存策略处理历史日志。</p>' +
          '<div class="row gap org-confirm-actions"><button type="button" class="btn" onclick="CH.org.cancelAuditMaintenance()">取消</button>' +
          '<button type="button" class="btn danger" id="org-maint-confirm-btn" onclick="CH.org.confirmAuditMaintenance()">确认执行</button></div>' +
        '</div>' +
        '<div id="org-maint-result" class="org-maint-result hidden"></div>' +
        '<div class="org-settings-sub"><div class="org-settings-label">归档文件</div><div id="org-archives-list" class="org-archives"></div></div>' +
      '</section>';
  }
  function paintSettings() {
    var s = state.auditSettings;
    var body = q('#org-settings-body');
    if (!body) { return; }
    if (s.status === 'loading') {
      body.innerHTML = '<div class="adm-state"><div class="adm-loading-dots"></div><div class="adm-state-title">加载日志设置…</div></div>';
      syncSettingsButtons();
      return;
    }
    if (s.status === 'error') {
      body.innerHTML = '<div class="adm-state"><div class="adm-state-title">日志设置加载失败</div>' +
        '<div class="adm-state-sub">' + esc(s.error || '请稍后重试') + '</div>' +
        '<button type="button" class="btn primary" onclick="CH.org.retryAuditSettings()">重新加载</button></div>';
      syncSettingsButtons();
      return;
    }
    var notice = s.notice
      ? '<div id="org-settings-msg" class="banner ' + (s.notice.kind === 'ok' ? 'info' : 'warn') + '">' + esc(s.notice.text) + '</div>'
      : '<div id="org-settings-msg" class="banner warn hidden"></div>';
    body.innerHTML = notice + settingsFormHtml(s.data || normalizeAuditSettings({}), s.categories || []);
    paintArchives();
    paintMaintenanceResult();
    syncSettingsButtons();
  }
  function setSettingsNotice(kind, text) {
    var s = state.auditSettings;
    s.notice = text ? { kind: kind === 'ok' ? 'ok' : 'err', text: String(text) } : null;
    var el = q('#org-settings-msg');
    if (!el) { return; }
    el.textContent = text ? String(text) : '';
    el.className = 'banner ' + (kind === 'ok' ? 'info' : 'warn') + (text ? '' : ' hidden');
  }
  function syncSettingsButtons() {
    var s = state.auditSettings;
    var btn = q('#org-settings-save');
    if (btn) {
      btn.disabled = !(s.status === 'ready' && !s.saving && !s.maintaining);
      btn.textContent = s.saving ? '保存中…' : '保存设置';
    }
    var mb = q('#org-maint-btn');
    if (mb) {
      mb.disabled = !(s.status === 'ready' && !s.saving && !s.maintaining) || !!s.confirmingMaintenance;
      mb.textContent = s.maintaining ? '执行中…' : '立即归档并清理';
    }
  }
  async function loadAuditSettings() {
    if (!settingsModalOpen()) { return; }
    var s = state.auditSettings;
    var seq = ++s.seq;
    s.status = 'loading';
    s.error = '';
    s.saving = false;
    s.confirmingMaintenance = false;
    paintSettings();
    try {
      var raw = await API.auditSettings();
      if (seq !== s.seq || !settingsModalOpen()) { return; }
      s.data = normalizeAuditSettings(raw);
      s.categories = normalizeSettingsCategories(raw, s.data);
      s.status = 'ready';
    } catch (e) {
      if (seq !== s.seq || !settingsModalOpen()) { return; }
      s.status = 'error';
      s.error = (e && e.message) || '加载失败';
    }
    paintSettings();
    syncSettingsButtons();
  }
  function retryAuditSettings() { loadAuditSettings(); }
  function paintArchives() {
    var box = q('#org-archives-list');
    if (!box) { return; }
    var s = state.auditSettings;
    if (s.archivesStatus === 'loading') {
      box.innerHTML = '<div class="org-empty-inline">加载归档文件…</div>';
      return;
    }
    if (s.archivesStatus === 'error') {
      box.innerHTML = '<div class="org-inline-error">归档列表加载失败：' + esc(s.archivesError || '请重试') +
        ' <button type="button" class="btn small" onclick="CH.org.retryAuditArchives()">重试</button></div>';
      return;
    }
    if (!s.archives.length) {
      box.innerHTML = '<div class="org-empty-inline">暂无归档文件。执行“立即归档并清理”后会在此显示。</div>';
      return;
    }
    box.innerHTML = s.archives.map(function (a) {
      var sub = [formatBytes(a.size_bytes), fmtDateTime(a.created_at)];
      if (a.records !== null && a.records !== undefined) { sub.push(a.records + ' 条记录'); }
      return '<div class="org-archive-item"><div class="org-archive-main"><b class="org-archive-name">' + esc(a.name || '（未命名）') + '</b>' +
        '<div class="org-member-sub">' + sub.map(function (x) { return '<span>' + esc(x) + '</span>'; }).join('<span class="org-sep">·</span>') + '</div>' +
        '</div></div>';
    }).join('');
  }
  async function loadAuditArchives() {
    var s = state.auditSettings;
    var seq = ++s.archivesSeq;
    s.archivesStatus = 'loading';
    s.archivesError = '';
    paintArchives();
    try {
      var raw = await API.listAuditArchives();
      if (seq !== s.archivesSeq) { return; }
      s.archives = normalizeAuditArchives(raw);
      s.archivesStatus = 'ready';
    } catch (e) {
      if (seq !== s.archivesSeq) { return; }
      s.archivesStatus = 'error';
      s.archivesError = (e && e.message) || '加载失败';
    }
    paintArchives();
  }
  function retryAuditArchives() { loadAuditArchives(); }
  function paintMaintenanceResult() {
    var box = q('#org-maint-result');
    if (!box) { return; }
    var res = state.auditSettings.lastMaintenance;
    if (!res) {
      box.classList.add('hidden');
      box.innerHTML = '';
      return;
    }
    var parts = [];
    if (res.archived_records !== undefined && res.archived_records !== null) { parts.push('归档 ' + res.archived_records + ' 条记录'); }
    if (Array.isArray(res.archive_files)) { parts.push('生成归档文件 ' + res.archive_files.length + ' 个'); }
    else if (res.archive_files !== undefined && res.archive_files !== null) { parts.push('生成归档文件 ' + res.archive_files + ' 个'); }
    if (res.deleted_records !== undefined && res.deleted_records !== null) { parts.push('清理 ' + res.deleted_records + ' 条'); }
    if (res.remaining_records !== undefined && res.remaining_records !== null) { parts.push('剩余 ' + res.remaining_records + ' 条'); }
    if (!parts.length) { parts.push('执行完成'); }
    box.innerHTML = '<div class="banner info"><b>归档并清理完成：</b>' + esc(parts.join('，')) + '</div>';
    box.classList.remove('hidden');
  }
  function openAuditSettings() {
    if (!isAuditSettingsOperator()) { toast('仅超级管理员可设置日志记录与归档'); return; }
    var s = state.auditSettings;
    s.seq++;
    s.archivesSeq++;
    s.status = 'loading';
    s.error = '';
    s.data = null;
    s.categories = [];
    s.notice = null;
    s.saving = false;
    s.maintaining = false;
    s.confirmingMaintenance = false;
    s.lastMaintenance = null;
    s.archivesStatus = 'loading';
    s.archivesError = '';
    s.archives = [];
    var body = '<div id="org-settings-body" class="org-settings"><div class="adm-state"><div class="adm-loading-dots"></div>' +
      '<div class="adm-state-title">加载日志设置…</div></div></div>';
    var footer = '<button type="button" class="btn" onclick="CHAPP.closeModal()">关闭</button>' +
      '<button type="button" class="btn primary" id="org-settings-save" onclick="CH.org.saveAuditSettings()" disabled>保存设置</button>';
    if (!modalOpen('日志设置', body, footer)) { return; }
    var m = q('#modal-root .modal');
    if (m) { m.classList.add('org-settings-modal'); }
    syncSettingsButtons();
    loadAuditSettings();
    loadAuditArchives();
  }
  function readSettingsNumber(id, label) {
    var raw = valueOf('#' + id).trim();
    if (raw === '') { return { error: label + '不能为空' }; }
    var n = Number(raw);
    if (!isFinite(n) || n < 0) { return { error: label + '必须是不小于 0 的数字' }; }
    if (Math.floor(n) !== n) { return { error: label + '必须是整数' }; }
    return { value: n };
  }
  async function saveAuditSettings() {
    var s = state.auditSettings;
    if (s.saving || s.maintaining || s.status !== 'ready') { return; }
    var dir = valueOf('#org-set-archive-dir').trim();
    if (dir) {
      if (/^(?:[A-Za-z]:|[\\/])/.test(dir) || dir.split(/[\\/]+/).indexOf('..') >= 0) {
        setSettingsNotice('err', '归档目录必须是相对数据目录的路径，不能是绝对路径或包含 ..');
        return;
      }
    }
    var nums = {
      maxRecords: readSettingsNumber('org-set-max-records', '最大记录数'),
      maxSize: readSettingsNumber('org-set-max-size', '最大容量（MB）'),
      retentionDays: readSettingsNumber('org-set-retention-days', '保留天数'),
      archiveDays: readSettingsNumber('org-set-archive-days', '归档保留天数')
    };
    var numKeys = Object.keys(nums);
    for (var i = 0; i < numKeys.length; i++) {
      if (nums[numKeys[i]].error) { setSettingsNotice('err', nums[numKeys[i]].error); return; }
    }
    var cats = [];
    var boxes = document.querySelectorAll('input[name="org-set-cat"]');
    for (var j = 0; j < boxes.length; j++) { if (boxes[j].checked) { cats.push(boxes[j].value); } }
    var enabledEl = q('#org-set-enabled');
    var enabled = !!(enabledEl && enabledEl.checked);
    var detailEl = q('#org-set-detail');
    var detail = detailEl ? detailEl.value : 'standard';
    if (['basic', 'standard', 'full'].indexOf(detail) < 0) { detail = 'standard'; }
    var archiveBefore = q('#org-set-archive-before');
    var archiveEnabled = q('#org-set-archive-enabled');
    var compress = q('#org-set-archive-compress');
    var payload = {
      enabled: enabled,
      record_categories: cats,
      detail_level: detail,
      retention: {
        max_records: nums.maxRecords.value,
        max_size_mb: nums.maxSize.value,
        retention_days: nums.retentionDays.value,
        archive_before_delete: !!(archiveBefore && archiveBefore.checked)
      },
      archive: {
        enabled: !!(archiveEnabled && archiveEnabled.checked),
        dir: dir,
        compress: !!(compress && compress.checked),
        retention_days: nums.archiveDays.value
      }
    };
    setSettingsNotice('', '');
    s.saving = true;
    syncSettingsButtons();
    try {
      await API.updateAuditSettings(payload);
      s.saving = false;
      s.notice = { kind: 'ok', text: '日志设置已保存' };
      toast('日志设置已保存');
      await loadAuditSettings();
      if (state.tab === 'audit') {
        loadAuditOptions();
        loadAudit(true);
      }
    } catch (e) {
      s.saving = false;
      syncSettingsButtons();
      var msg = (e && e.message) || '保存失败';
      setSettingsNotice('err', msg);
      toast(msg);
    }
  }
  function askAuditMaintenance() {
    var s = state.auditSettings;
    if (s.saving || s.maintaining || s.status !== 'ready') { return; }
    s.confirmingMaintenance = true;
    var box = q('#org-maint-confirm');
    if (box) { box.classList.remove('hidden'); }
    syncSettingsButtons();
  }
  function cancelAuditMaintenance() {
    var s = state.auditSettings;
    s.confirmingMaintenance = false;
    var box = q('#org-maint-confirm');
    if (box) { box.classList.add('hidden'); }
    syncSettingsButtons();
  }
  async function confirmAuditMaintenance() {
    var s = state.auditSettings;
    if (s.saving || s.maintaining || s.status !== 'ready') { return; }
    s.confirmingMaintenance = false;
    s.maintaining = true;
    s.lastMaintenance = null;
    var confirmBox = q('#org-maint-confirm');
    if (confirmBox) { confirmBox.classList.add('hidden'); }
    var resultBox = q('#org-maint-result');
    if (resultBox) { resultBox.classList.add('hidden'); resultBox.innerHTML = ''; }
    syncSettingsButtons();
    try {
      var res = await API.auditMaintenance({ archive: true, cleanup: true });
      s.maintaining = false;
      s.lastMaintenance = (res && typeof res === 'object') ? res : {};
      if (settingsModalOpen()) {
        setSettingsNotice('', '');
        syncSettingsButtons();
        paintMaintenanceResult();
      }
      toast('归档并清理完成');
      loadAuditArchives();
      if (state.tab === 'audit') {
        loadAuditOptions();
        loadAudit(true);
      }
    } catch (e) {
      s.maintaining = false;
      syncSettingsButtons();
      var msg = (e && e.message) || '执行失败';
      if (settingsModalOpen()) { setSettingsNotice('err', msg); }
      toast(msg);
    }
  }

  // ---------------- 视图入口 ----------------
  function showAccounts(v) {
    state.tab = 'accounts';
    if (!perm().can_manage_users) {
      v.innerHTML = noPermissionView('无账号管理权限', '当前账号没有账号管理权限（仅超级管理员、管理员与部门主管可管理范围内账号）。');
      return;
    }
    loadAccounts();
  }
  function showAudit(v) {
    state.tab = 'audit';
    if (!perm().can_view_audit) {
      v.innerHTML = noPermissionView('无操作记录查看权限', '当前账号没有查看操作记录的权限（仅超级管理员、管理员与部门主管可查看范围内记录）。');
      return;
    }
    initAudit();
    paintAuditSkeleton(v);
    syncAuditFilterControls();
    loadAuditOptions();
    loadAudit(true);
  }
  function show(tab) {
    var v = q('#view');
    if (!v) { return; }
    var c = v.closest ? v.closest('.container') : null;
    if (c) { c.classList.add('adm-wide'); }
    if (CH.admin && CH.admin.state) { CH.admin.state.activeTab = tab; }
    if (tab === 'audit') { showAudit(v); return; }
    if (tab === 'accounts') { showAccounts(v); return; }
  }

  CH.org = {
    show: show,
    state: state,
    refreshAccounts: refreshAccounts,
    setAccountQuery: setAccountQuery,
    setRoleFilter: setRoleFilter,
    setAllCollapsed: setAllCollapsed,
    toggleGroup: toggleGroup,
    openAccountForm: openAccountForm,
    onFormTypeChange: onFormTypeChange,
    confirmAccountSave: confirmAccountSave,
    toggleAccountStatus: toggleAccountStatus,
    openDeleteAccount: openDeleteAccount,
    confirmDeleteAccount: confirmDeleteAccount,
    openResetPassword: openResetPassword,
    confirmResetPassword: confirmResetPassword,
    copyCred: copyCred,
    setAuditMode: setAuditMode,
    setAuditActor: setAuditActor,
    setAuditHazard: setAuditHazard,
    setAuditQuery: setAuditQuery,
    applyAuditQuery: applyAuditQuery,
    setAuditCategory: setAuditCategory,
    setAuditDate: setAuditDate,
    resetAuditFilters: resetAuditFilters,
    retryAudit: function () { loadAudit(false); },
    retryAuditOptions: loadAuditOptions,
    auditPage: auditPage,
    openAuditSettings: openAuditSettings,
    saveAuditSettings: saveAuditSettings,
    askAuditMaintenance: askAuditMaintenance,
    cancelAuditMaintenance: cancelAuditMaintenance,
    confirmAuditMaintenance: confirmAuditMaintenance,
    retryAuditSettings: retryAuditSettings,
    retryAuditArchives: retryAuditArchives
  };
})();
