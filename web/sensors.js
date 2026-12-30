/* 传感器与模拟读数（零构建，挂载 window.CH.sensors）
 *
 * 读权限：can_view_sensors；常规编辑与模拟：超管 / 管理员；主管增删另看 can_create_delete。
 * 阈值权限独立，由 CH.sensorAccess 按账号加载，模块缺失时不提供阈值编辑入口。
 * 页面只按权限裁剪按钮，真正的鉴权由后端强制执行。
 * 兼容列表 {items|sensors|list} 或数组、读数 {sensor, items|readings} 或数组、
 * 批量模拟 {items|sensors|updated} 等返回形状。
 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  var API = CH.api;
  var D = CH.dict || {};

  var TYPE_OPTIONS = [
    ['smoke', '烟雾'], ['gas', '燃气'], ['temperature', '温度'],
    ['water', '漏水'], ['electric', '电流'], ['co2', 'CO₂']
  ];
  var TYPE_LABELS = {
    smoke: '烟雾', smoke_detector: '烟雾',
    gas: '燃气', gas_detector: '燃气',
    temperature: '温度', temp: '温度',
    water: '漏水', leak: '漏水', leakage: '漏水', water_leak: '漏水',
    electric: '电流', electricity: '电流', current: '电流', elec: '电流',
    co2: 'CO₂', 'co₂': 'CO₂',
    humidity: '湿度', pressure: '压力', pm25: 'PM2.5'
  };
  var TYPE_GROUPS = {
    smoke: ['smoke', 'smoke_detector'],
    gas: ['gas', 'gas_detector'],
    temperature: ['temperature', 'temp'],
    water: ['water', 'leak', 'leakage', 'water_leak'],
    electric: ['electric', 'electricity', 'current', 'elec'],
    co2: ['co2', 'co₂']
  };
  var TYPE_LABEL_TO_KEY = {
    '烟雾': 'smoke', '烟感': 'smoke', '燃气': 'gas', '温度': 'temperature',
    '漏水': 'water', '电流': 'electric', 'co₂': 'co2', 'co2': 'co2'
  };
  var STATUS_LABELS = { normal: '正常', warning: '预警', alarm: '告警', offline: '离线' };
  var STATUS_TONES = { normal: 'ok', warning: 'warn', alarm: 'high', offline: 'off' };

  var state = {
    ownerId: 0,
    seq: 0,
    modalSeq: 0,
    historySeq: 0,
    tab: 'sensors',
    status: 'idle',
    error: '',
    actionError: '',
    sensors: [],
    buildings: [],
    buildingsStatus: 'idle',
    buildingsPromise: null,
    q: '',
    typeFilter: 'all',
    statusFilter: 'all',
    busy: {},
    bulkBusy: false,
    formOpening: false,
    form: { mode: 'create', id: 0, saving: false, token: 0 },
    history: { seq: 0, sensorId: 0, status: 'idle', error: '', actionError: '', items: [], sensor: null },
    delete: { id: 0, busy: false, error: '', token: 0 }
  };

  // ---------------- 基础工具 ----------------
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  function q(sel) { return document.querySelector(sel); }
  function icon(name) { return (typeof CH.icon === 'function') ? CH.icon(name) : ''; }
  function toast(msg) {
    if (window.CHAPP && window.CHAPP.toast) { window.CHAPP.toast(msg); return; }
    var el = document.getElementById('toast');
    if (!el) { return; }
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { el.classList.add('hidden'); }, 2200);
  }
  function truthy(v) { return v === true || v === 1 || v === '1' || v === 'true'; }
  function boolish(v, fallback) {
    if (v === undefined || v === null || v === '') { return fallback; }
    if (typeof v === 'boolean') { return v; }
    if (typeof v === 'number') { return v !== 0; }
    var s = String(v).toLowerCase();
    return !(s === '0' || s === 'false' || s === 'off' || s === 'no');
  }
  function currentUser() { return (CH.state && CH.state.user) || {}; }
  function currentUserId() { return Number(currentUser().id) || 0; }
  function perm() { return (CH.perm && CH.perm.of) ? CH.perm.of(currentUser()) : {}; }
  function canView() {
    return perm().can_view_sensors === true;
  }
  function canManage() {
    var p = perm();
    return p.can_view_sensors && (p.is_super || p.is_admin) && p.can_manage_sensors !== false;
  }
  function canCreateDelete() {
    return canManage() || (canView() && perm().is_supervisor && CH.sensorAccess?.canCreateDelete?.() === true);
  }
  function isDelegate() {
    var p = perm();
    return !p.is_super && !p.is_admin && !p.is_supervisor;
  }
  function fmtTime(v) {
    if (!v) { return '—'; }
    if (D.fmtTime) { return D.fmtTime(v); }
    var d = new Date(v);
    return isNaN(d.getTime()) ? String(v) : d.toLocaleString();
  }
  function fmtNum(v) {
    if (v === null || v === undefined || v === '') { return ''; }
    if (typeof v === 'number' && isFinite(v)) { return String(Math.round(v * 100) / 100); }
    return String(v);
  }
  function withUnit(v, unit) {
    var n = fmtNum(v);
    if (!n) { return '—'; }
    return n + (unit ? ' ' + unit : '');
  }
  function asArray(data, keys) {
    if (Array.isArray(data)) { return data; }
    if (data && typeof data === 'object') {
      for (var i = 0; i < keys.length; i++) {
        if (Array.isArray(data[keys[i]])) { return data[keys[i]]; }
      }
    }
    return [];
  }
  function isEnabled(s) { return boolish(s && s.enabled, true); }
  function isSimulated(s) { return boolish(s && s.simulated, false); }
  function normStatus(v) {
    var k = String(v == null ? '' : v).toLowerCase();
    return STATUS_LABELS[k] ? k : '';
  }
  /** 停用的传感器不再产生实时状态，统一按“离线”呈现，与“离线 / 停用”统计一致。 */
  function effectiveStatus(s) {
    if (!isEnabled(s)) { return 'offline'; }
    return normStatus(s && s.status) || 'unknown';
  }
  function statusInfo(s) {
    var k = effectiveStatus(s);
    if (STATUS_LABELS[k]) { return { key: k, label: STATUS_LABELS[k], tone: STATUS_TONES[k] }; }
    var raw = (s && s.status) ? String(s.status) : '未知';
    return { key: 'unknown', label: raw, tone: 'off' };
  }
  function typeLabel(t) {
    var raw = String(t == null ? '' : t).trim();
    if (!raw) { return '未分类'; }
    return TYPE_LABELS[raw] || TYPE_LABELS[raw.toLowerCase()] || raw;
  }
  function typeGroup(t) {
    var low = String(t == null ? '' : t).trim().toLowerCase();
    var keys = Object.keys(TYPE_GROUPS);
    for (var i = 0; i < keys.length; i++) {
      if (TYPE_GROUPS[keys[i]].indexOf(low) >= 0) { return keys[i]; }
    }
    return 'other';
  }
  function typeValueFromInput(raw) {
    var v = String(raw == null ? '' : raw).trim();
    if (!v) { return ''; }
    var low = v.toLowerCase();
    if (TYPE_LABEL_TO_KEY[low]) { return TYPE_LABEL_TO_KEY[low]; }
    for (var i = 0; i < TYPE_OPTIONS.length; i++) {
      if (TYPE_OPTIONS[i][0] === low) { return TYPE_OPTIONS[i][0]; }
    }
    return v;
  }
  function buildingName(s) {
    if (!s) { return ''; }
    if (s.building_name) { return String(s.building_name); }
    if (s.building != null && s.building !== '') {
      for (var i = 0; i < state.buildings.length; i++) {
        if (String(state.buildings[i].id) === String(s.building)) { return String(state.buildings[i].name || ''); }
      }
    }
    if (s.building_id != null && s.building_id !== '') {
      for (var j = 0; j < state.buildings.length; j++) {
        if (String(state.buildings[j].id) === String(s.building_id)) { return String(state.buildings[j].name || ''); }
      }
    }
    return '';
  }
  function sensorById(id) {
    for (var i = 0; i < state.sensors.length; i++) {
      if (String(state.sensors[i].id) === String(id)) { return state.sensors[i]; }
    }
    return null;
  }
  function modalOpen(title, body, footer, cls) {
    if (!window.CHAPP || !window.CHAPP.openModal) { return 0; }
    state.modalSeq += 1;
    window.CHAPP.openModal(title, body, footer);
    var m = q('.modal');
    if (m && cls) { m.classList.add(cls); }
    return state.modalSeq;
  }
  function modalClose() {
    state.modalSeq += 1;
    if (window.CHAPP && window.CHAPP.closeModal) { window.CHAPP.closeModal(); }
  }

  // ---------------- 状态重置 ----------------
  function resetForUser(uid) {
    CH.sensorAccess?.reset();
    state.seq++;
    state.historySeq++;
    state.ownerId = uid;
    state.sensors = [];
    state.q = '';
    state.typeFilter = 'all';
    state.statusFilter = 'all';
    state.busy = {};
    state.bulkBusy = false;
    state.formOpening = false;
    state.form = { mode: 'create', id: 0, saving: false, token: 0 };
    state.history = { seq: state.historySeq, sensorId: 0, status: 'idle', error: '', actionError: '', items: [], sensor: null };
    state.delete = { id: 0, busy: false, error: '', token: 0 };
    state.status = 'idle';
    state.error = '';
    state.actionError = '';
  }
  function ensureOwner() {
    var uid = currentUserId();
    if (state.ownerId !== uid) { resetForUser(uid); return true; }
    return false;
  }

  function denyView() {
    resetForUser(currentUserId());
    state.status = 'denied';
    if (q('.sen-history-modal, .sen-delete-modal, .sen-form-modal')) { modalClose(); }
    if (q('#sen-view')) { paintAll(); }
    window.CHAPP?.onSensorAccessRevoked?.();
  }

  // 外壳切页或登出会替换 #view；只在传感器页存活期间保留授权信息。
  var accessWatcher;
  function watchAccess(view) {
    accessWatcher?.disconnect();
    if (!CH.sensorAccess) { return; }
    accessWatcher = new MutationObserver(function () {
      if (view.isConnected) { return; }
      accessWatcher.disconnect();
      resetForUser(0);
      if (q('.sen-history-modal, .sen-delete-modal, .sen-form-modal')) { modalClose(); }
    });
    accessWatcher.observe(q('#app'), { childList: true });
  }

  // ---------------- 加载 ----------------
  function ensureBuildingsLoaded(force) {
    if (!force && state.buildingsStatus === 'ready') { return Promise.resolve(); }
    if (state.buildingsPromise && !force) { return state.buildingsPromise; }
    state.buildingsStatus = 'loading';
    state.buildingsPromise = API.listBuildings().then(function (data) {
      var arr = asArray(data, ['items', 'buildings', 'list']);
      state.buildings = arr.filter(function (b) { return b && b.id !== undefined && b.id !== null; });
      state.buildingsStatus = 'ready';
    }).catch(function () {
      state.buildingsStatus = 'error';
    }).then(function () {
      state.buildingsPromise = null;
    });
    return state.buildingsPromise;
  }

  async function loadSensors(opts) {
    opts = opts || {};
    ensureOwner();
    if (!canView()) { return; }
    var owner = currentUser();
    var seq = ++state.seq;
    // 受转授员工的查看权限随转授失效。重新校验期间不复用上次的列表。
    if (isDelegate()) { state.sensors = []; }
    state.status = 'loading';
    if (opts.clearError !== false) { state.actionError = ''; }
    if (opts.force) { paintAll(true); }
    else if (q('#sen-view')) { paintAll(); }
    try {
      // 旧服务不支持阈值权限接口时，仍照常展示点位、读数和原有操作。
      var [list, access] = await Promise.allSettled([
        API.listSensors(),
        Promise.resolve().then(function () { return CH.sensorAccess?.load(); })
      ]);
      if (seq !== state.seq || owner !== currentUser()) { return; }
      if (access.status === 'rejected') { CH.sensorAccess?.reset(); }
      if (list.status === 'rejected') { throw list.reason; }
      if (isDelegate() && !CH.sensorAccess?.canEdit()) {
        throw new Error('暂时无法确认转授权限，请刷新重试。');
      }
      var data = list.value;
      state.sensors = asArray(data, ['items', 'sensors', 'list']).filter(function (x) { return x && typeof x === 'object'; });
      state.status = 'ready';
      state.error = '';
    } catch (e) {
      if (seq !== state.seq || owner !== currentUser()) { return; }
      if (e.status === 403) { denyView(); return; }
      state.status = 'error';
      state.error = (e && e.message) || '传感器加载失败';
    }
    if (seq === state.seq && q('#sen-view')) { paintAll(); }
  }

  function refresh() { return loadSensors(); }

  // ---------------- 视图 ----------------
  function headHtml() {
    var manager = canManage();
    var loading = state.status === 'loading';
    var locked = loading || state.bulkBusy;
    var buttons = '<button type="button" class="btn" id="sen-refresh-btn" onclick="CH.sensors.refresh()"' +
      (locked ? ' disabled' : '') + '>' + (loading ? '刷新中…' : '刷新') + '</button>';
    if (manager) {
      buttons += '<button type="button" class="btn primary" id="sen-demo-btn" onclick="CH.sensors.openDemo()">演示设置</button>' +
        '<button type="button" class="btn" id="sen-simulate-all-btn" onclick="CH.sensors.simulateAll()"' +
        (locked ? ' disabled' : '') + '>' + (state.bulkBusy ? '模拟中…' : '一键模拟读数（写入）') + '</button>';
    }
    if (canCreateDelete()) {
      buttons += '<button type="button" class="btn" id="sen-add-btn" onclick="CH.sensors.openForm(0)"' +
        (locked ? ' disabled' : '') + '>＋ 新增传感器</button>';
    }
    if (!loading && CH.sensorAccess) { buttons += CH.sensorAccess.header(); }
    var note = manager ? '「演示设置」仅在本机回放。列表中的随机模拟会写入服务端读数历史。'
      : isDelegate() ? '转授范围仅限查看点位、读数与设置阈值，不含点位管理或再次转授。'
      : canCreateDelete() ? '可新增和删除点位。编辑点位资料和模拟读数请联系管理员。'
      : '可查看点位和读数历史。';
    return '<div class="sen-head"><div class="sen-head-main"><p class="sen-lead">' + note +
      '</p></div><div class="sen-head-actions">' + buttons + '</div></div>';
  }

  function stats() {
    var out = { total: 0, normal: 0, warning: 0, alarm: 0, offline: 0, stopped: 0, enabled: 0, unknown: 0 };
    state.sensors.forEach(function (s) {
      out.total += 1;
      var enabled = isEnabled(s);
      if (!enabled) { out.stopped += 1; }
      else { out.enabled += 1; }
      var k = effectiveStatus(s);
      if (k === 'normal') { out.normal += 1; }
      else if (k === 'warning') { out.warning += 1; }
      else if (k === 'alarm') { out.alarm += 1; }
      // 停用传感器按离线展示，但单独计入“停用”，避免在“离线 / 停用”卡重复相加。
      else if (k === 'offline') { if (enabled) { out.offline += 1; } }
      else { out.unknown += 1; }
    });
    return out;
  }
  function statHtml(key, label, value, sub, tone) {
    return '<div class="sen-stat sen-stat-' + tone + '" data-stat="' + key + '">' +
      '<span class="sen-stat-label">' + esc(label) + '</span>' +
      '<b class="sen-stat-value">' + esc(value) + '</b><small>' + esc(sub) + '</small></div>';
  }
  function statsHtml() {
    var s = stats();
    var offTotal = s.offline + s.stopped;
    return '<div class="sen-stats">' +
      statHtml('total', '传感器总数', s.total, '启用 ' + s.enabled + ' · 停用 ' + s.stopped, 'primary') +
      statHtml('normal', '正常', s.normal, '状态正常', 'ok') +
      statHtml('warning', '预警', s.warning, '需关注', 'warn') +
      statHtml('alarm', '告警', s.alarm, '需立即处理', 'high') +
      statHtml('offline', '离线 / 停用', offTotal, '离线 ' + s.offline + ' · 停用 ' + s.stopped, 'muted') +
      '</div>';
  }
  function filteredSensors() {
    var kw = String(state.q || '').trim().toLowerCase();
    return state.sensors.filter(function (s) {
      if (state.typeFilter !== 'all' && typeGroup(s.type) !== state.typeFilter) { return false; }
      if (state.statusFilter !== 'all' && effectiveStatus(s) !== state.statusFilter) { return false; }
      if (!kw) { return true; }
      var hay = [s.name, s.code, typeLabel(s.type), s.building_name, s.location, buildingName(s)].join(' ').toLowerCase();
      return hay.indexOf(kw) >= 0;
    });
  }
  function countText() {
    var total = state.sensors.length;
    if (!total) { return '共 0 个传感器'; }
    var active = String(state.q || '').trim() || state.typeFilter !== 'all' || state.statusFilter !== 'all';
    if (!active) { return '共 ' + total + ' 个传感器'; }
    return '筛选结果 ' + filteredSensors().length + ' / ' + total + ' 个';
  }
  function optionHtml(value, label, current) {
    return '<option value="' + esc(value) + '"' + (String(current) === String(value) ? ' selected' : '') + '>' + esc(label) + '</option>';
  }
  function toolbarHtml() {
    var typeOpts = optionHtml('all', '全部类型', state.typeFilter);
    TYPE_OPTIONS.forEach(function (t) { typeOpts += optionHtml(t[0], t[1], state.typeFilter); });
    typeOpts += optionHtml('other', '其他', state.typeFilter);
    var statusOpts = optionHtml('all', '全部状态', state.statusFilter);
    ['normal', 'warning', 'alarm', 'offline'].forEach(function (k) { statusOpts += optionHtml(k, STATUS_LABELS[k], state.statusFilter); });
    return '<div class="sen-toolbar">' +
      '<label class="sen-search"><span class="sen-sr">搜索传感器</span>' +
      '<input class="input" id="sen-search" type="search" autocomplete="off" placeholder="搜索名称 / 编号 / 位置 / 楼栋" value="' + esc(state.q) +
      '" oninput="CH.sensors.setQuery(this.value)" /></label>' +
      '<label class="sen-select"><span class="sen-sr">按类型筛选</span><select id="sen-type-filter" onchange="CH.sensors.setTypeFilter(this.value)">' + typeOpts + '</select></label>' +
      '<label class="sen-select"><span class="sen-sr">按状态筛选</span><select id="sen-status-filter" onchange="CH.sensors.setStatusFilter(this.value)">' + statusOpts + '</select></label>' +
      '<button type="button" class="btn small sen-clear" id="sen-clear-filters" onclick="CH.sensors.clearFilters()">清除筛选</button>' +
      '<span class="sen-count" id="sen-count">' + esc(countText()) + '</span></div>';
  }
  function statusBadge(s) {
    var st = statusInfo(s);
    return '<span class="badge sen-status-badge sen-status-' + esc(st.tone) + '" data-status="' + esc(st.key) + '">' + esc(st.label) + '</span>';
  }
  function tagsHtml(s) {
    var tags = statusBadge(s);
    if (isSimulated(s)) { tags += '<span class="badge sen-sim-badge">模拟</span>'; }
    if (!isEnabled(s)) { tags += '<span class="badge sen-off-badge">已停用</span>'; }
    return tags;
  }
  function canActOnCards() {
    return state.status !== 'loading' && !state.bulkBusy;
  }
  function cardHtml(s) {
    var id = Number(s.id);
    var b = buildingName(s);
    var unit = s.unit ? String(s.unit) : '';
    var valText = fmtNum(s.value);
    var hasVal = valText !== '';
    var thText = withUnit(s.threshold, unit);
    var locked = !canActOnCards();
    var busy = !!state.busy[String(s.id)];
    var manager = canManage();
    var actions = '<button type="button" class="btn small" data-sen-action="history" onclick="CH.sensors.openHistory(' + id + ')">查看历史</button>';
    if (!locked && CH.sensorAccess) { actions += CH.sensorAccess.action(s); }
    if (manager) {
      actions += '<button type="button" class="btn small" data-sen-action="simulate" onclick="CH.sensors.simulateSensor(' + id + ')"' +
        (locked || busy ? ' disabled' : '') + '>' + (busy ? '模拟中…' : '模拟读数（写入）') + '</button>' +
        '<button type="button" class="btn small" data-sen-action="edit" onclick="CH.sensors.openForm(' + id + ')"' +
        (locked ? ' disabled' : '') + '>编辑</button>';
    }
    if (canCreateDelete()) {
      actions += '<button type="button" class="btn small danger" data-sen-action="delete" onclick="CH.sensors.askDelete(' + id + ')"' +
        (locked ? ' disabled' : '') + '>删除</button>';
    }
    return '<article class="sen-card" data-sensor-id="' + esc(s.id) + '" data-status="' + esc(effectiveStatus(s)) + '">' +
      '<div class="sen-card-top"><div class="sen-ident"><span class="sen-ident-icon">' + icon('sensors') + '</span>' +
      '<div class="sen-ident-main"><h3 class="sen-name">' + esc(s.name || '未命名传感器') + '</h3>' +
      '<div class="sen-sub"><span class="sen-code">' + esc(s.code || ('#' + s.id)) + '</span><span class="sen-type">' + esc(typeLabel(s.type)) + '</span></div></div></div>' +
      '<div class="sen-tags">' + tagsHtml(s) + '</div></div>' +
      '<div class="sen-reading"><div class="sen-value' + (hasVal ? '' : ' is-empty') + '"><b>' + esc(hasVal ? valText : '—') + '</b>' +
      (hasVal && unit ? '<span class="sen-unit">' + esc(unit) + '</span>' : '') + '</div>' +
      '<div class="sen-threshold"><span>阈值</span><b>' + esc(thText) + '</b></div></div>' +
      '<dl class="sen-facts">' +
      '<div><dt>楼栋</dt><dd>' + esc(b || '—') + '</dd></div>' +
      '<div><dt>位置</dt><dd>' + esc(s.location || '—') + '</dd></div>' +
      '<div><dt>最后读数</dt><dd>' + esc(fmtTime(s.last_reading_at)) + '</dd></div>' +
      '</dl>' +
      '<div class="sen-card-actions">' + actions + '</div></article>';
  }
  function listHtml() {
    if (!state.sensors.length) {
      return '<div class="sen-empty"><div class="sen-empty-icon">' + icon('sensors') + '</div>' +
        '<b>还没有传感器</b><p>新增模拟传感器后，可在这里查看点位、实时读数和历史记录。</p>' +
        (canCreateDelete() ? '<button type="button" class="btn primary" onclick="CH.sensors.openForm(0)">＋ 新增传感器</button>' : '') + '</div>';
    }
    var items = filteredSensors();
    if (!items.length) {
      return '<div class="sen-empty"><b>没有符合筛选条件的传感器</b><p>试试更换关键词，或清除类型 / 状态筛选。</p>' +
        '<button type="button" class="btn" onclick="CH.sensors.clearFilters()">清除筛选</button></div>';
    }
    return items.map(cardHtml).join('');
  }
  function alertHtml(msg, retry) {
    return '<div class="sen-alert" role="alert"><span>' + esc(msg) + '</span>' +
      (retry ? '<button type="button" class="btn small" onclick="CH.sensors.refresh()">重试</button>' : '') + '</div>';
  }
  function buildView() {
    if (state.status === 'denied') { return deniedHtml(); }
    var head = headHtml();
    var hasData = state.sensors.length > 0;
    if (!hasData && state.status === 'loading') {
      return '<div class="sen-view" id="sen-view">' + head +
        '<div class="sen-state" role="status"><span class="sen-spinner" aria-hidden="true"></span><b>正在加载传感器…</b>' +
        '<p>读取点位与最新读数</p></div></div>';
    }
    if (!hasData && state.status === 'error') {
      return '<div class="sen-view" id="sen-view">' + head +
        '<div class="sen-state sen-state-error" role="alert"><span class="sen-state-icon">' + icon('sensors') + '</span>' +
        '<b>传感器加载失败</b><p>' + esc(state.error || '请稍后重试') + '</p>' +
        '<button type="button" class="btn primary" onclick="CH.sensors.refresh()">重新加载</button></div></div>';
    }
    var banner = '';
    if (state.status === 'error') { banner += alertHtml('加载失败：' + (state.error || '请稍后重试'), true); }
    if (state.actionError) { banner += alertHtml(state.actionError, false); }
    return '<div class="sen-view" id="sen-view">' + head + banner + statsHtml() + toolbarHtml() +
      '<div class="sen-list" id="sen-list">' + listHtml() + '</div></div>';
  }
  function paintAll(force) {
    if (!force && !q('#sen-view')) { return; }
    var v = q('#view');
    if (!v) { return; }
    v.innerHTML = buildView();
  }
  function paintList() {
    var box = q('#sen-list');
    if (!box) { return; }
    box.innerHTML = listHtml();
    var count = q('#sen-count');
    if (count) { count.textContent = countText(); }
  }
  function deniedHtml() {
    return '<div class="sen-view" id="sen-view"><div class="sen-state sen-state-error">' +
      '<span class="sen-state-icon">' + icon('sensors') + '</span><b>无传感器查看权限</b>' +
      '<p>当前账号未获授权或授权已失效。如需使用，请联系主管或超级管理员。</p></div></div>';
  }

  // ---------------- 筛选 ----------------
  function setQuery(v) { state.q = String(v == null ? '' : v); paintList(); }
  function setTypeFilter(v) { state.typeFilter = String(v || 'all'); paintList(); }
  function setStatusFilter(v) { state.statusFilter = String(v || 'all'); paintList(); }
  function clearFilters() {
    state.q = '';
    state.typeFilter = 'all';
    state.statusFilter = 'all';
    if (q('#sen-view')) { paintAll(); }
  }
  function dismissError() {
    state.actionError = '';
    if (q('#sen-view')) { paintAll(); }
  }

  // ---------------- 本地演示：点位及阈值取自 DEFAULT_SENSORS，回放值为固定示例 ----------------
  // 仅使用内存中的场景；与列表、读数接口及设置表单隔离。
  var DEMO_SCENES = [
    {"type":"gas","name":"第一食堂燃气间燃气探测器","code":"GAS-1CAN-02","unit":"%LEL","threshold":25,"values":[8,23.1,29,8]},
    {"type":"smoke","name":"3实验楼2楼试剂间烟雾探测器","code":"SMK-3LAB-01","unit":"%obs/m","threshold":2.5,"values":[0.35,2,2.8,0.35]},
    {"type":"temperature","name":"2实验楼1楼配电间温度传感器","code":"TEMP-2LAB-01","unit":"℃","threshold":55,"values":[32,44,61,32]}
  ];
  var DEMO_STEPS = ['初始读数', '读数升高', '超过阈值', '恢复正常'];

  // 输入至多两位小数。用整数比较，避免 80% 的临界值受浮点误差影响。
  function demoStatus(value, threshold) {
    var v = Math.round(value * 100), t = Math.round(threshold * 100);
    return v > t ? 'alarm' : v * 5 >= t * 4 ? 'warning' : 'normal';
  }

  function demoChart(scene, step) {
    var top = Math.max.apply(null, scene.values) * 1.2;
    function y(value) { return 148 - value / top * 138; }
    function x(i) { return 35 + i * 450 / (scene.values.length - 1); }
    function guide(value, color) {
      return `<line x1="0" x2="520" y1="${y(value)}" y2="${y(value)}" stroke="var(--${color})" stroke-dasharray="6 5"/>`;
    }
    var points = scene.values.map(function (v, i) { return x(i) + ',' + y(v); });
    var dots = scene.values.map(function (v, i) {
      var tone = STATUS_TONES[demoStatus(v, scene.threshold)];
      return `<g transform="translate(${x(i)} ${y(v)})">
        <circle r="${i === step ? 8 : 5}" fill="var(--${i <= step ? tone : 'card'})" stroke="var(--${i <= step ? 'card' : 'text3'})" stroke-width="2"/>
        ${i <= step ? `<text y="-14" text-anchor="middle">${v}</text>` : ''}</g>`;
    }).join('');
    return `<svg viewBox="0 0 520 154" role="img" aria-label="读数趋势：${scene.values.slice(0, step + 1).join(' → ')} ${scene.unit}">
      ${guide(scene.threshold, 'high')}${guide(scene.threshold * 0.8, 'warn')}
      <polyline fill="none" stroke="var(--edge)" stroke-width="3" stroke-dasharray="5 5" points="${points.join(' ')}"/>
      <polyline fill="none" stroke="var(--primary)" stroke-width="4" stroke-linejoin="round" points="${points.slice(0, step + 1).join(' ')}"/>
      ${dots}</svg>`;
  }

  function openDemo() {
    if (!canManage() || !q('#sen-view')) { return; }
    var view = q('#view'), owner = currentUserId();
    var scene, step, timer = null;
    // 换掉 #sen-view：之前发出的列表刷新请求即使稍后完成，也不会覆盖演示。
    view.innerHTML = `<section id="sen-demo" aria-labelledby="sen-demo-title">
      <header class="sen-demo-banner">
        <h2 id="sen-demo-title">演示设置</h2>
        <p><b>仅模拟</b> · 本地回放，不写入服务端，不联动工单</p>
        <button type="button" id="sen-demo-close" aria-label="关闭演示" title="关闭演示 (Esc)">×</button>
      </header>
      <div class="sen-demo-controls">
        <label>场景点位<select id="sen-demo-scene">${DEMO_SCENES.map(function (s) { return optionHtml(s.type, s.name, 'gas'); }).join('')}</select></label>
        <label>播放间隔<select id="sen-demo-interval"><option value="1000">1 秒</option><option value="2000" selected>2 秒</option><option value="4000">4 秒</option></select></label>
        <div class="sen-demo-buttons">
          <button type="button" class="btn primary" id="sen-demo-play">自动播放</button>
          <button type="button" class="btn" id="sen-demo-next">下一步</button>
          <button type="button" class="btn" id="sen-demo-reset">重置</button>
          <button type="button" class="btn" id="sen-demo-end">结束演示</button>
        </div>
      </div>
      <div class="sen-demo-grid">
        <section class="sen-demo-card">
          <div class="sen-demo-heading"><h3 id="sen-demo-name"></h3><span class="sen-code" id="sen-demo-code"></span></div>
          <div class="sen-demo-current" aria-live="polite" aria-atomic="true">
            <span>当前读数</span><strong id="sen-demo-value"></strong><span id="sen-demo-unit"></span><b id="sen-demo-status"></b>
            <span id="sen-demo-progress"></span>
          </div>
          <div id="sen-demo-chart"></div>
          <div class="sen-demo-legend"><span>读数趋势</span><span>预警线 <b id="sen-demo-warning"></b></span><span>阈值 <b id="sen-demo-limit"></b></span></div>
        </section>
        <section class="sen-demo-card">
          <div class="sen-demo-heading"><h3>过程记录</h3><small>最新在前</small></div>
          <ol id="sen-demo-log"></ol>
          <p class="sen-demo-rule">读数低于阈值的 80% 为正常，达到 80% 至等于阈值为预警，超过阈值才告警。</p>
        </section>
      </div>
      <form class="sen-demo-card" id="sen-demo-form" novalidate autocomplete="off">
        <div class="sen-demo-heading"><h3>手动试算</h3><small>仅用于本次判断，不修改点位或回放数据</small></div>
        <div class="sen-demo-trial">
          <label>手动读数 <span class="sen-demo-unit"></span><input class="input" id="sen-demo-manual" type="number" inputmode="decimal" min="0" max="9999.99" step="0.01" required></label>
          <label>固定阈值 <span class="sen-demo-unit"></span><input class="input" id="sen-demo-threshold" type="number" readonly></label>
          <button class="btn ghost" type="submit" id="sen-demo-apply">试算</button>
          <output id="sen-demo-result" role="status"></output>
        </div>
      </form>
    </section>`;
    var panel = q('#sen-demo');
    function el(id) { return panel.querySelector('#sen-demo-' + id); }
    function stop() {
      clearInterval(timer);
      timer = null;
    }
    function draw() {
      var value = scene.values[step], status = demoStatus(value, scene.threshold);
      var done = step === scene.values.length - 1;
      if (done) { stop(); }
      el('play').textContent = timer ? '暂停' : done ? '重新播放' : '自动播放';
      el('next').disabled = done;
      el('value').textContent = value;
      el('status').dataset.status = status;
      el('status').className = 'badge sen-status-badge sen-status-' + STATUS_TONES[status];
      el('status').textContent = STATUS_LABELS[status];
      el('progress').textContent = (timer ? '播放中' : done ? '回放完成' : step ? '已暂停' : '待播放') + ' · ' + (step + 1) + ' / ' + scene.values.length;
      el('chart').innerHTML = demoChart(scene, step);
      el('log').innerHTML = scene.values.slice(0, step + 1).map(function (v, i) {
        var st = demoStatus(v, scene.threshold);
        return `<li><span>0${i + 1}</span>${DEMO_STEPS[i]}<b>${withUnit(v, scene.unit)}</b>${statusBadge({status: st})}</li>`;
      }).reverse().join('');
    }
    function clearTrial() {
      el('result').textContent = '';
      delete el('result').dataset.status;
    }
    function reset() {
      stop();
      step = 0;
      scene = DEMO_SCENES[el('scene').selectedIndex];
      el('name').textContent = scene.name;
      el('code').textContent = scene.code;
      el('unit').textContent = scene.unit;
      el('warning').textContent = fmtNum(scene.threshold * 0.8);
      el('limit').textContent = scene.threshold;
      panel.querySelectorAll('.sen-demo-unit').forEach(function (node) { node.textContent = scene.unit; });
      el('threshold').value = scene.threshold;
      el('manual').value = fmtNum(scene.threshold * 0.8);
      clearTrial();
      draw();
    }
    function advance() {
      if (!panel.isConnected || owner !== currentUserId() || !canManage()) { close(); return; }
      if (step < scene.values.length - 1) { step++; }
      draw();
    }
    function play() {
      stop();
      if (step === scene.values.length - 1) { step = 0; }
      timer = setInterval(advance, Number(el('interval').value));
      draw();
    }
    function close() {
      stop();
      observer.disconnect();
      document.removeEventListener('keydown', escapeDemo);
      window.removeEventListener('pagehide', close);
      if (!panel.isConnected) { return; }
      if (owner !== currentUserId() || !canManage()) { panel.remove(); return; }
      paintAll(true);
      q('#sen-demo-btn').focus();
    }
    function escapeDemo(event) {
      if (event.key === 'Escape' && (panel.contains(event.target) || event.target === document.body)) { close(); }
    }
    // 正常切页、查看详情和退出登录会替换 #app 的直接子节点；同页重绘替换 #view 内容。
    var observer = new MutationObserver(function () { if (!panel.isConnected) { close(); } });
    observer.observe(q('#app'), { childList: true });
    observer.observe(view, { childList: true });
    document.addEventListener('keydown', escapeDemo);
    window.addEventListener('pagehide', close);
    el('close').onclick = el('end').onclick = close;
    el('scene').onchange = el('reset').onclick = reset;
    el('interval').onchange = function () { if (timer) { play(); } };
    el('play').onclick = function () { if (timer) { stop(); draw(); } else { play(); } };
    el('next').onclick = function () { stop(); advance(); };
    el('form').oninput = clearTrial;
    el('form').onsubmit = function (event) {
      event.preventDefault();
      stop();
      draw();
      var manual = el('manual'), result = el('result');
      if (!manual.validity.valid) {
        result.dataset.status = 'error';
        result.textContent = '请输入 0–9999.99 之间的读数，最多两位小数。';
        return;
      }
      var v = manual.valueAsNumber, t = scene.threshold;
      var st = demoStatus(v, t);
      result.dataset.status = st;
      var warning = fmtNum(t * 0.8);
      result.textContent = STATUS_LABELS[st] + ' · ' + (st === 'alarm' ? v + ' > ' + t : st === 'warning' ? warning + ' ≤ ' + v + ' ≤ ' + t : v + ' < ' + warning);
    };
    reset();
    el('scene').focus();
  }

  // ---------------- 服务端随机模拟读数 ----------------
  function countBatchResult(resp) {
    if (!resp) { return null; }
    if (Array.isArray(resp)) { return resp.length; }
    if (typeof resp === 'object') {
      var arr = resp.items || resp.sensors || resp.updated_sensors || resp.results;
      if (Array.isArray(arr)) { return arr.length; }
      if (typeof resp.updated === 'number') { return resp.updated; }
      if (typeof resp.count === 'number') { return resp.count; }
    }
    return null;
  }
  async function simulateAll() {
    if (!canManage()) { toast('仅管理员或超级管理员可模拟读数'); return; }
    if (state.bulkBusy || state.status === 'loading') { return; }
    ensureOwner();
    state.bulkBusy = true;
    state.actionError = '';
    if (q('#sen-view')) { paintAll(); }
    try {
      var resp = await API.simulateSensors({});
      var n = countBatchResult(resp);
      state.bulkBusy = false;
      toast(n === null ? '已完成批量模拟读数' : (n > 0 ? ('已模拟 ' + n + ' 个传感器') : '没有可模拟的传感器'));
      await loadSensors({ clearError: true });
    } catch (e) {
      state.bulkBusy = false;
      state.actionError = '批量模拟失败：' + ((e && e.message) || '请稍后重试');
      if (q('#sen-view')) { paintAll(); }
      toast(state.actionError);
    }
  }
  function simulateResult(resp, sensor) {
    var value;
    if (resp && typeof resp === 'object') {
      if (resp.value !== undefined) { value = resp.value; }
      else if (resp.reading && resp.reading.value !== undefined) { value = resp.reading.value; }
      else if (resp.sensor && resp.sensor.value !== undefined) { value = resp.sensor.value; }
    }
    if (value === undefined || value === null) { return '已生成模拟读数'; }
    var unit = (sensor && sensor.unit) || '';
    if (!unit && resp && resp.sensor && resp.sensor.unit) { unit = resp.sensor.unit; }
    return '已生成模拟读数：' + withUnit(value, unit);
  }
  async function simulateSensor(id, fromHistory) {
    if (!canManage()) { toast('仅管理员或超级管理员可模拟读数'); return; }
    ensureOwner();
    var sid = Number(id);
    var key = String(id);
    if (state.busy[key]) { return; }
    var sensor = sensorById(sid) || (state.history.sensor && String(state.history.sensor.id) === key ? state.history.sensor : null);
    state.busy[key] = true;
    if (!fromHistory) { state.actionError = ''; }
    if (q('.sen-history-modal') && state.history.sensorId === sid) {
      state.history.actionError = '';
      paintHistoryModal();
    } else if (q('#sen-view')) {
      paintAll();
    }
    try {
      var resp = await API.simulateSensor(sid, {});
      delete state.busy[key];
      toast(simulateResult(resp, sensor));
      var tasks = [loadSensors({ clearError: false })];
      if (q('.sen-history-modal') && state.history.sensorId === sid) {
        tasks.push(loadHistory(sid, { quiet: true }));
      }
      await Promise.all(tasks);
    } catch (e) {
      delete state.busy[key];
      var msg = (e && e.message) || '请稍后重试';
      if (q('.sen-history-modal') && state.history.sensorId === sid) {
        state.history.actionError = '模拟失败：' + msg;
        paintHistoryModal();
      } else {
        state.actionError = '模拟失败：' + msg;
        if (q('#sen-view')) { paintAll(); }
      }
      toast('模拟读数失败：' + msg);
    }
  }

  // ---------------- 读数历史 ----------------
  function readingTime(r) {
    return (r && (r.recorded_at || r.reading_at || r.created_at || r.at || r.timestamp)) || '';
  }
  function readingValue(r) {
    if (!r) { return null; }
    if (r.value !== undefined) { return r.value; }
    if (r.reading_value !== undefined) { return r.reading_value; }
    return null;
  }
  function normalizeReadings(data) {
    var arr = asArray(data, ['items', 'readings', 'list', 'records']);
    arr = arr.filter(function (x) { return x && typeof x === 'object'; });
    // 最近读数优先；后端若已倒序，稳定排序会保持原顺序。
    var anyTime = arr.some(function (r) { var d = new Date(readingTime(r)); return !isNaN(d.getTime()); });
    if (anyTime) {
      arr = arr.slice().sort(function (a, b) {
        var ta = new Date(readingTime(a)).getTime(), tb = new Date(readingTime(b)).getTime();
        ta = isNaN(ta) ? 0 : ta; tb = isNaN(tb) ? 0 : tb;
        return tb - ta;
      });
    }
    return arr.slice(0, 20);
  }
  function historySensor(data, id) {
    if (data && !Array.isArray(data) && data.sensor && typeof data.sensor === 'object') { return data.sensor; }
    return sensorById(id) || state.history.sensor || null;
  }
  function historyTitle() {
    var s = state.history.sensor || sensorById(state.history.sensorId);
    return '读数历史 · ' + ((s && s.name) || ('传感器 #' + state.history.sensorId));
  }
  function historyHtml() {
    var h = state.history;
    var s = h.sensor || sensorById(h.sensorId) || {};
    var unit = s.unit ? String(s.unit) : '';
    var head = '<div class="sen-history-head"><div class="sen-history-ident"><h4>' + esc(s.name || '传感器') + '</h4>' +
      '<div class="sen-sub"><span class="sen-code">' + esc(s.code || ('#' + h.sensorId)) + '</span>' +
      '<span class="sen-type">' + esc(typeLabel(s.type)) + '</span></div></div>' +
      '<div class="sen-tags">' + (s.id !== undefined ? tagsHtml(s) : '') + '</div></div>' +
      '<div class="sen-history-facts"><span>当前值 <b>' + esc(withUnit(s.value, unit)) + '</b></span>' +
      '<span>阈值 <b>' + esc(withUnit(s.threshold, unit)) + '</b></span>' +
      '<span>位置 <b>' + esc((buildingName(s) || '—') + (s.location ? ' · ' + s.location : '')) + '</b></span></div>';
    if (h.actionError) {
      head += '<div class="sen-inline-error" role="alert">' + esc(h.actionError) + '</div>';
    }
    if (h.status === 'loading') {
      return head + '<div class="sen-history-state" role="status"><span class="sen-spinner" aria-hidden="true"></span>加载读数中…</div>';
    }
    if (h.status === 'error') {
      return head + '<div class="sen-history-state sen-history-error" role="alert"><p>读数加载失败：' + esc(h.error || '请稍后重试') + '</p>' +
        '<button type="button" class="btn small" onclick="CH.sensors.retryHistory(' + Number(h.sensorId) + ')">重试</button></div>';
    }
    if (!h.items.length) {
      return head + '<div class="sen-history-state">暂无读数记录' +
        (canManage() ? '，可点击下方“模拟读数”生成一条。' : '。') + '</div>';
    }
    var rows = h.items.map(function (r) {
      var st = normStatus(r.status);
      return '<div class="sen-reading-row" data-reading-status="' + esc(st || '') + '">' +
        '<time>' + esc(fmtTime(readingTime(r))) + '</time>' +
        '<span class="sen-reading-value">' + esc(withUnit(readingValue(r), unit)) + '</span>' +
        (st ? '<span class="badge sen-status-badge sen-status-' + STATUS_TONES[st] + '">' + STATUS_LABELS[st] + '</span>' : '<span></span>') +
        '</div>';
    }).join('');
    return head + '<div class="sen-reading-list">' + rows + '</div>' +
      '<p class="sen-history-note">显示最近 ' + h.items.length + ' 条读数。</p>';
  }
  function historyFooter() {
    var h = state.history;
    var busy = !!state.busy[String(h.sensorId)];
    var html = '';
    if (canManage()) {
      html += '<button type="button" class="btn primary" id="sen-history-simulate" onclick="CH.sensors.simulateSensor(' + Number(h.sensorId) + ', true)"' +
        (busy ? ' disabled' : '') + '>' + (busy ? '模拟中…' : '模拟读数（写入）') + '</button>';
    }
    html += '<button type="button" class="btn" onclick="CH.sensors.closeHistory()">关闭</button>';
    return html;
  }
  function paintHistoryModal() {
    modalOpen(historyTitle(), historyHtml(), historyFooter(), 'sen-history-modal');
  }
  async function loadHistory(id, opts) {
    if (!canView()) { return; }
    opts = opts || {};
    var sid = Number(id);
    var h = state.history;
    var seq = ++state.historySeq;
    h.seq = seq;
    h.sensorId = sid;
    if (!h.sensor || String(h.sensor.id) !== String(sid)) { h.sensor = sensorById(sid) || null; }
    h.status = 'loading';
    h.error = '';
    if (!opts.quiet) {
      h.items = [];
      paintHistoryModal();
    }
    try {
      var data = await API.sensorReadings(sid, 20);
      if (seq !== state.historySeq) { return; }
      h.items = normalizeReadings(data);
      h.sensor = historySensor(data, sid);
      h.status = 'ready';
      h.error = '';
    } catch (e) {
      if (seq !== state.historySeq) { return; }
      if (e.status === 403) { denyView(); return; }
      h.status = 'error';
      h.error = (e && e.message) || '读数加载失败';
    }
    if (seq === state.historySeq && q('.sen-history-modal') && state.history.sensorId === sid) {
      paintHistoryModal();
    }
  }
  function openHistory(id) {
    if (!canView()) { toast('当前账号无权查看传感器数据'); return; }
    ensureOwner();
    var sid = Number(id);
    if (!sensorById(sid)) { toast('传感器不存在，请刷新列表'); return; }
    var h = state.history;
    h.sensor = sensorById(sid);
    h.items = [];
    h.error = '';
    h.actionError = '';
    h.status = 'idle';
    loadHistory(sid, {});
  }
  function retryHistory(id) { loadHistory(Number(id), {}); }
  function closeHistory() {
    state.historySeq += 1;
    state.history.items = [];
    state.history.sensorId = 0;
    state.history.sensor = null;
    modalClose();
  }

  // ---------------- 新增 / 编辑 ----------------
  function buildingFieldHtml(sensor) {
    var list = state.buildings.slice();
    var curId = (sensor && sensor.building_id !== undefined && sensor.building_id !== null && sensor.building_id !== '') ? String(sensor.building_id) : '';
    var curName = sensor ? String(sensor.building_name || '') : '';
    var found = curId && list.some(function (b) { return String(b.id) === curId; });
    if (curId && !found) { list.push({ id: curId, name: curName || ('楼栋 #' + curId) }); }
    if (!list.length) {
      return '<label class="field sen-field-full"><span>楼栋 *</span><input class="input" id="sen-f-building-manual" autocomplete="off" value="' + esc(curName) +
        '" placeholder="例如：3实验楼" /><p class="sen-hint">' +
        (state.buildingsStatus === 'error' ? '楼栋列表加载失败，可直接输入楼栋名称。' : '请输入楼栋名称。') + '</p></label>';
    }
    var manual = !curId && !!curName;
    var options = '<option value="">请选择楼栋</option>';
    list.forEach(function (b) {
      options += '<option value="' + esc(b.id) + '" data-name="' + esc(b.name || '') + '"' +
        (curId === String(b.id) ? ' selected' : '') + '>' + esc(b.name || ('楼栋 #' + b.id)) + '</option>';
    });
    options += '<option value="__manual__"' + (manual ? ' selected' : '') + '>手动输入楼栋名称…</option>';
    return '<div class="field sen-field-full"><label class="sen-label" for="sen-f-building">楼栋 *</label>' +
      '<select id="sen-f-building" onchange="CH.sensors.toggleManualBuilding(this.value)">' + options + '</select>' +
      '<input class="input sen-manual-building' + (manual ? '' : ' hidden') + '" id="sen-f-building-manual" autocomplete="off" value="' +
      esc(manual ? curName : '') + '" placeholder="输入楼栋名称" />' +
      '<p class="sen-hint">' + (state.buildingsStatus === 'error'
        ? '楼栋列表加载失败；可选择“手动输入楼栋名称”。'
        : '从楼栋列表选择；不在列表中时可选择“手动输入楼栋名称”。') + '</p></div>';
  }
  function formBodyHtml(sensor) {
    var editing = !!sensor;
    var name = sensor ? (sensor.name || '') : '';
    var type = sensor ? (sensor.type || '') : '';
    var unit = sensor ? (sensor.unit || '') : '';
    var location = sensor ? (sensor.location || '') : '';
    var initialThreshold = !editing && CH.sensorAccess?.canEdit()
      ? '<label class="field"><span>初始阈值（可选，≥ 0）</span><input class="input" id="sen-f-threshold" type="number" min="0" step="any" inputmode="decimal" placeholder="超过阈值触发告警" /></label>'
      : '';
    var enabled = sensor ? isEnabled(sensor) : true;
    var typeList = TYPE_OPTIONS.map(function (t) { return '<option value="' + esc(t[0]) + '">' + esc(t[1]) + '</option>'; }).join('');
    var half = editing
      ? '<div class="field sen-field-full sen-check-field"><label class="sen-check"><input type="checkbox" id="sen-f-enabled"' + (enabled ? ' checked' : '') + ' /> 启用该传感器</label>' +
        '<p class="sen-hint">停用后不再产生实时模拟读数；历史读数仍可查看。</p></div>'
      : '<label class="field"><span>初始模拟值（可选）</span><input class="input" id="sen-f-value" type="number" step="any" inputmode="decimal" placeholder="留空由系统生成" /></label>' +
        '<div class="field sen-check-field"><label class="sen-check"><input type="checkbox" id="sen-f-enabled"' + (enabled ? ' checked' : '') + ' /> 启用该传感器</label>' +
        '<p class="sen-hint">新增后默认标记为“模拟”传感器。</p></div>';
    return '<div class="sen-form">' +
      '<div class="sen-form-note">' + (editing
        ? '修改传感器名称、类型、楼栋、位置、单位与启用状态。此处不修改阈值。'
        : canManage() ? '新增模拟传感器。保存后可在列表中点击“模拟读数（写入）”生成读数。'
        : '请核对点位信息。创建后仅管理员可以修改点位资料或模拟读数。') + '</div>' +
      '<div class="sen-form-grid">' +
      '<label class="field sen-field-full"><span>名称 *</span><input class="input" id="sen-f-name" autocomplete="off" value="' + esc(name) +
      '" placeholder="例如：3实验楼配电间温度" /></label>' +
      '<label class="field"><span>类型 *</span><input class="input" id="sen-f-type" list="sen-type-options" autocomplete="off" value="' + esc(type) +
      '" placeholder="smoke / temperature …" /><datalist id="sen-type-options">' + typeList + '</datalist></label>' +
      '<label class="field"><span>单位</span><input class="input" id="sen-f-unit" autocomplete="off" value="' + esc(unit) +
      '" placeholder="如 ℃、%、ppm、A" /></label>' +
      buildingFieldHtml(sensor) +
      '<label class="field"><span>位置</span><input class="input" id="sen-f-location" autocomplete="off" value="' + esc(location) +
      '" placeholder="如 一楼东侧配电间" /></label>' +
      initialThreshold +
      half +
      '</div>' +
      '<div id="sen-form-error" class="sen-inline-error' + '' + '" role="alert" hidden></div>' +
      '</div>';
  }
  function formFooterHtml(editing) {
    return '<button type="button" class="btn" id="sen-form-cancel" onclick="CH.sensors.closeForm()">取消</button>' +
      '<button type="button" class="btn primary" id="sen-form-submit" onclick="CH.sensors.saveForm()">' + (editing ? '保存修改' : '创建传感器') + '</button>';
  }
  function formError(msg) {
    var el = q('#sen-form-error');
    if (!el) { return; }
    if (msg) { el.textContent = String(msg); el.hidden = false; el.classList.remove('hidden'); }
    else { el.textContent = ''; el.hidden = true; el.classList.add('hidden'); }
  }
  function failForm(msg, selector) {
    formError(msg);
    var el = selector ? q(selector) : null;
    if (el && el.focus) { try { el.focus(); } catch (e) { /* ignore */ } }
  }
  function setFormBusy(busy) {
    var f = state.form;
    if (!f) { return; }
    f.saving = !!busy;
    var submit = q('#sen-form-submit');
    if (submit) {
      submit.disabled = !!busy;
      submit.textContent = busy ? '保存中…' : (f.mode === 'edit' ? '保存修改' : '创建传感器');
    }
    var cancel = q('#sen-form-cancel');
    if (cancel) { cancel.disabled = !!busy; }
  }
  async function openForm(id) {
    ensureOwner();
    if (q('.sen-form-modal') || state.formOpening) { return; }
    var sid = Number(id) || 0;
    var owner = currentUser();
    if (sid ? !canManage() : !canCreateDelete()) { toast('当前账号无权执行该操作'); return; }
    var sensor = sid ? sensorById(sid) : null;
    if (sid && !sensor) { toast('传感器不存在，请刷新列表'); return; }
    state.formOpening = true;
    try {
      if (state.buildingsStatus !== 'ready') { await ensureBuildingsLoaded(); }
    } finally {
      state.formOpening = false;
    }
    if (owner !== currentUser() || !q('#sen-view')) { return; }
    if (sid ? !canManage() : !canCreateDelete()) { toast('当前账号无权执行该操作'); return; }
    var mode = sensor ? 'edit' : 'create';
    var f = { mode: mode, id: sensor ? Number(sensor.id) : 0, saving: false, token: 0 };
    state.form = f;
    f.token = modalOpen(sensor ? '编辑传感器' : '新增传感器', formBodyHtml(sensor), formFooterHtml(!!sensor), 'sen-form-modal');
    if (!f.token) { toast('弹窗组件不可用，请刷新页面后重试'); return; }
    var nameEl = q('#sen-f-name');
    if (nameEl && nameEl.focus) { try { nameEl.focus(); } catch (e) { /* ignore */ } }
  }
  function closeForm() {
    state.form = { mode: 'create', id: 0, saving: false, token: 0 };
    modalClose();
  }
  function toggleManualBuilding(value) {
    var input = q('#sen-f-building-manual');
    if (!input) { return; }
    if (value === '__manual__') {
      input.classList.remove('hidden');
      try { input.focus(); } catch (e) { /* ignore */ }
    } else {
      input.classList.add('hidden');
    }
  }
  function readNumber(selector, label, min) {
    var el = q(selector);
    var raw = el ? String(el.value || '').trim() : '';
    if (!raw) { return { ok: true, value: null }; }
    var n = Number(raw);
    if (!isFinite(n)) { return { ok: false, msg: label + '需为数字' }; }
    if (min !== undefined && n < min) { return { ok: false, msg: label + '不能小于 ' + min }; }
    return { ok: true, value: n };
  }
  function readBuilding() {
    var sel = q('#sen-f-building');
    if (sel) {
      var v = sel.value;
      if (v === '__manual__') {
        var manualEl = q('#sen-f-building-manual');
        var nm = manualEl ? String(manualEl.value || '').trim() : '';
        if (!nm) { return { ok: false, msg: '请输入楼栋名称', selector: '#sen-f-building-manual' }; }
        return { ok: true, building_id: null, building_name: nm };
      }
      if (!v) { return { ok: false, msg: '请选择楼栋', selector: '#sen-f-building' }; }
      var opt = sel.options[sel.selectedIndex];
      var name = opt ? (opt.getAttribute('data-name') || opt.textContent || '') : '';
      return { ok: true, building_id: /^-?\d+$/.test(v) ? Number(v) : v, building_name: String(name).trim() };
    }
    var manual = q('#sen-f-building-manual');
    var text = manual ? String(manual.value || '').trim() : '';
    if (!text) { return { ok: false, msg: '请输入楼栋名称', selector: '#sen-f-building-manual' }; }
    return { ok: true, building_id: null, building_name: text };
  }
  async function saveForm() {
    var f = state.form;
    if (!f || f.saving || !q('.sen-form-modal')) { return; }
    if (f.mode === 'edit' ? !canManage() : !canCreateDelete()) { formError('权限已变更，请刷新后重试'); return; }
    var nameEl = q('#sen-f-name');
    var typeEl = q('#sen-f-type');
    var name = nameEl ? String(nameEl.value || '').trim() : '';
    var type = typeValueFromInput(typeEl ? typeEl.value : '');
    var unitEl = q('#sen-f-unit');
    var locEl = q('#sen-f-location');
    var enabledEl = q('#sen-f-enabled');
    if (!name) { failForm('请填写传感器名称', '#sen-f-name'); return; }
    if (!type) { failForm('请填写传感器类型', '#sen-f-type'); return; }
    var b = readBuilding();
    if (!b.ok) { failForm(b.msg, b.selector); return; }
    var payload = {
      name: name,
      type: type,
      location: locEl ? String(locEl.value || '').trim() : '',
      unit: unitEl ? String(unitEl.value || '').trim() : '',
      enabled: !!(enabledEl && enabledEl.checked)
    };
    if (b.building_id !== null && b.building_id !== undefined) { payload.building_id = b.building_id; }
    if (b.building_name) { payload.building_name = b.building_name; }
    if (f.mode === 'create') {
      if (CH.sensorAccess?.canEdit()) {
        var th = readNumber('#sen-f-threshold', '初始阈值', 0);
        if (!th.ok) { failForm(th.msg, '#sen-f-threshold'); return; }
        if (th.value !== null) { payload.threshold = th.value; }
      }
      var init = readNumber('#sen-f-value', '初始模拟值');
      if (!init.ok) { failForm(init.msg, '#sen-f-value'); return; }
      payload.simulated = true;
      if (init.value !== null) { payload.value = init.value; }
    }
    var token = f.token;
    var editing = f.mode === 'edit';
    var sensorId = f.id;
    formError('');
    setFormBusy(true);
    try {
      if (editing) { await API.updateSensor(sensorId, payload); }
      else { await API.createSensor(payload); }
      if (state.form !== f || state.ownerId !== currentUserId()) { return; }
      state.form = { mode: 'create', id: 0, saving: false, token: 0 };
      if (state.modalSeq === token && q('.sen-form-modal')) { modalClose(); }
      toast(editing ? '传感器已更新' : '传感器已新增');
      await loadSensors();
    } catch (e) {
      if (state.form !== f || state.ownerId !== currentUserId()) { return; }
      if (e.status === 403) {
        if (q('.sen-form-modal')) { closeForm(); }
        toast('权限已变更，点位未保存');
        await refresh();
        return;
      }
      var msg = (e && e.message) || '请稍后重试';
      f.saving = false;
      if (state.modalSeq === token && q('.sen-form-modal')) {
        setFormBusy(false);
        formError('保存失败：' + msg);
      } else {
        toast('保存失败：' + msg);
      }
    }
  }

  // ---------------- 删除 ----------------
  function askDelete(id) {
    if (!canCreateDelete()) { toast('当前账号无权删除传感器'); return; }
    ensureOwner();
    var sensor = sensorById(id);
    if (!sensor) { toast('传感器不存在，请刷新列表'); return; }
    if (!canActOnCards()) { return; }
    state.delete = { id: Number(id), busy: false, error: '', token: 0 };
    var d = state.delete;
    var body = '<div class="sen-confirm">将删除传感器 <b>' + esc(sensor.name || '未命名传感器') + '</b>（' + esc(sensor.code || ('#' + sensor.id)) + '）。</div>' +
      '<p class="sen-hint">删除后该传感器的配置与读数记录将一并移除，无法恢复。</p>' +
      '<div id="sen-delete-error" class="sen-inline-error" role="alert" hidden></div>';
    var footer = '<button type="button" class="btn" id="sen-delete-cancel" onclick="CH.sensors.closeDelete()">取消</button>' +
      '<button type="button" class="btn danger" id="sen-delete-submit" onclick="CH.sensors.confirmDelete()">确认删除</button>';
    d.token = modalOpen('删除传感器', body, footer, 'sen-delete-modal');
  }
  function closeDelete() {
    state.delete = { id: 0, busy: false, error: '', token: 0 };
    modalClose();
  }
  function deleteBusyUi(d, busy) {
    var submit = q('#sen-delete-submit');
    var cancel = q('#sen-delete-cancel');
    if (submit) { submit.disabled = !!busy; submit.textContent = busy ? '删除中…' : '确认删除'; }
    if (cancel) { cancel.disabled = !!busy; }
    var err = q('#sen-delete-error');
    if (err) {
      if (d && d.error) { err.textContent = d.error; err.hidden = false; err.classList.remove('hidden'); }
      else if (!busy) { err.textContent = ''; err.hidden = true; err.classList.add('hidden'); }
    }
  }
  async function confirmDelete() {
    var d = state.delete;
    if (!d || !d.id || d.busy || !q('.sen-delete-modal')) { return; }
    if (!canCreateDelete()) { toast('当前账号无权删除传感器'); return; }
    d.busy = true;
    d.error = '';
    deleteBusyUi(d, true);
    try {
      await API.deleteSensor(d.id);
      if (state.delete !== d || state.ownerId !== currentUserId()) { return; }
      state.delete = { id: 0, busy: false, error: '', token: 0 };
      if (q('.sen-delete-modal')) { modalClose(); }
      toast('传感器已删除');
      await loadSensors();
    } catch (e) {
      if (state.delete !== d || state.ownerId !== currentUserId()) { return; }
      if (e.status === 403) {
        if (q('.sen-delete-modal')) { closeDelete(); }
        toast('权限已变更，点位未删除');
        await refresh();
        return;
      }
      var msg = (e && e.message) || '请稍后重试';
      d.busy = false;
      if (q('.sen-delete-modal')) {
        d.error = '删除失败：' + msg;
        deleteBusyUi(d, false);
      } else {
        state.actionError = '删除失败：' + msg;
        if (q('#sen-view')) { paintAll(); }
      }
      toast('删除失败：' + msg);
    }
  }

  // 用户修改表单后清除旧的校验/保存错误提示；不改变已输入内容。
  document.addEventListener('input', function (ev) {
    if (ev.target && ev.target.closest && ev.target.closest('.sen-form-modal')) { formError(''); }
  });
  document.addEventListener('change', function (ev) {
    if (ev.target && ev.target.closest && ev.target.closest('.sen-form-modal')) { formError(''); }
  });

  // ---------------- 入口 ----------------
  function show(tab) {
    state.tab = 'sensors';
    ensureOwner();
    var v = q('#view');
    if (!v) { return; }
    var c = v.closest ? v.closest('.container') : null;
    if (c) { c.classList.add('adm-wide'); }
    if (CH.admin && CH.admin.state) { CH.admin.state.activeTab = 'sensors'; }
    state.actionError = '';
    if (!canView()) {
      resetForUser(currentUserId());
      state.status = 'denied';
      v.innerHTML = deniedHtml();
      return;
    }
    watchAccess(v);
    state.status = 'loading';
    if (!isDelegate() && state.buildingsStatus !== 'ready' && state.buildingsStatus !== 'loading') {
      ensureBuildingsLoaded();
    }
    loadSensors({ force: true });
  }

  CH.sensors = {
    show: show,
    state: state,
    refresh: refresh,
    setQuery: setQuery,
    setTypeFilter: setTypeFilter,
    setStatusFilter: setStatusFilter,
    clearFilters: clearFilters,
    dismissError: dismissError,
    openDemo: openDemo,
    simulateAll: simulateAll,
    simulateSensor: simulateSensor,
    openHistory: openHistory,
    retryHistory: retryHistory,
    closeHistory: closeHistory,
    openForm: openForm,
    closeForm: closeForm,
    toggleManualBuilding: toggleManualBuilding,
    saveForm: saveForm,
    askDelete: askDelete,
    closeDelete: closeDelete,
    confirmDelete: confirmDelete
  };
})();
