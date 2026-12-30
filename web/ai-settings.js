/* AI 第三方模型接口配置（零构建，挂载 window.CH.aiSettings）
 *
 * 权限：仅超级管理员（is_super && can_manage_config）。
 * 接口：GET/PUT /admin/providers、POST /admin/providers/models。
 * 安全：API Key 只存在于当前输入框与提交的请求体中；不回显、不写 localStorage、不输出日志。
 * PUT 时未修改密钥的已有提供方不带 api_key，由后端按 id 保留已存密钥。
 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  var API = CH.api;

  function blankForm() {
    return { mode: '', id: '', token: 0, saving: false, fetching: false, models: [], fetchState: 'idle', fetchError: '', fetchNonce: 0, hasKey: false };
  }
  function blankDelete() {
    return { id: '', token: 0, busy: false, error: '' };
  }

  var state = {
    ownerId: 0,
    seq: 0,
    modalSeq: 0,
    tab: 'ai-configs',
    status: 'idle',
    error: '',
    providers: [],
    active: '',
    busy: false,
    actionError: '',
    form: blankForm(),
    del: blankDelete()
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
  function isAllowed() {
    var p = perm();
    return !!(p.is_super && p.can_manage_config);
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
  function validBaseUrl(v) {
    var s = String(v || '').trim();
    if (!/^https?:\/\//i.test(s)) { return false; }
    try {
      var u = new URL(s);
      return !!u.hostname;
    } catch (e) { return false; }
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

  // ---------------- 提供方数据 ----------------
  function rawBuiltin(p) { return !!(p && (truthy(p.is_builtin) || p.id === 'builtin-rule')); }
  function pEnabled(p) { return boolish(p && p.enabled, true); }
  function pHasKey(p) { return !!(p && truthy(p.has_key)); }
  function normalizeProvider(p) {
    var builtin = rawBuiltin(p);
    return {
      id: (p && p.id !== undefined && p.id !== null) ? String(p.id) : '',
      name: (p && p.name) ? String(p.name) : (builtin ? '内置规则引擎' : '未命名接口'),
      kind: (builtin || (p && p.kind === 'rule')) ? 'rule' : 'llm',
      base_url: (p && p.base_url) ? String(p.base_url) : '',
      model: (p && p.model) ? String(p.model) : '',
      enabled: pEnabled(p),
      is_builtin: builtin,
      has_key: pHasKey(p)
    };
  }
  function defaultBuiltin() {
    return normalizeProvider({
      id: 'builtin-rule', name: '内置规则引擎', kind: 'rule', base_url: '', model: 'rule-v1',
      enabled: true, is_builtin: true, has_key: false
    });
  }
  function activeFrom(data) {
    if (!data || Array.isArray(data) || typeof data !== 'object') { return { has: false, value: '' }; }
    var keys = ['active', 'active_provider', 'active_id'];
    for (var i = 0; i < keys.length; i++) {
      if (Object.prototype.hasOwnProperty.call(data, keys[i]) && data[keys[i]] !== undefined && data[keys[i]] !== null) {
        var a = data[keys[i]];
        if (typeof a === 'object') { a = a.id || a.provider_id || ''; }
        return { has: true, value: String(a == null ? '' : a) };
      }
    }
    return { has: false, value: '' };
  }
  function normalizeEnvelope(data) {
    var rawList = [];
    var hasList = false;
    var activeInfo = { has: false, value: '' };
    if (Array.isArray(data)) {
      rawList = data;
      hasList = true;
    } else if (data && typeof data === 'object') {
      var keys = ['providers', 'items', 'list'];
      for (var i = 0; i < keys.length; i++) {
        if (Array.isArray(data[keys[i]])) { rawList = data[keys[i]]; hasList = true; break; }
      }
      activeInfo = activeFrom(data);
    }
    var list = [];
    for (var j = 0; j < rawList.length; j++) {
      if (rawList[j] && typeof rawList[j] === 'object') { list.push(normalizeProvider(rawList[j])); }
    }
    return { providers: list, active: activeInfo.value, hasActive: activeInfo.has, hasList: hasList };
  }
  function findProvider(id) {
    for (var i = 0; i < state.providers.length; i++) {
      if (String(state.providers[i].id) === String(id)) { return state.providers[i]; }
    }
    return null;
  }
  function builtinIdOf(list) {
    var arr = list || state.providers;
    for (var i = 0; i < arr.length; i++) {
      if (rawBuiltin(arr[i])) { return String(arr[i].id || 'builtin-rule'); }
    }
    return 'builtin-rule';
  }
  function activeFor(list, wanted) {
    if (wanted) {
      for (var i = 0; i < list.length; i++) { if (String(list[i].id) === String(wanted)) { return String(wanted); } }
    }
    return builtinIdOf(list);
  }
  function pickActive(env, list) {
    if (env.hasActive && env.active) { return env.active; }
    if (!env.hasActive && state.active && list.some(function (p) { return String(p.id) === String(state.active); })) { return state.active; }
    return builtinIdOf(list);
  }
  function payloadProvider(p) {
    var builtin = rawBuiltin(p);
    var o = {
      name: p.name || '',
      kind: builtin ? 'rule' : 'llm',
      base_url: p.base_url || '',
      model: p.model || '',
      enabled: pEnabled(p),
      is_builtin: builtin
    };
    if (p.id) { o.id = String(p.id); }
    return o;
  }
  function newProviderPayload(fields, key, id) {
    var o = {
      name: fields.name,
      kind: 'llm',
      base_url: fields.base_url,
      model: fields.model,
      enabled: fields.enabled,
      is_builtin: false
    };
    if (id) { o.id = String(id); }
    if (key) { o.api_key = key; }
    return o;
  }
  function applyEnvelope(res, fallbackActive) {
    var env = normalizeEnvelope(res);
    if (!env.hasList || !env.providers.length) { return false; }
    var list = env.providers.slice();
    if (!list.some(rawBuiltin)) { list.unshift(defaultBuiltin()); }
    state.providers = list;
    state.active = (env.hasActive && env.active) ? env.active : (fallbackActive || builtinIdOf(list));
    return true;
  }

  // ---------------- 状态重置 ----------------
  function resetForUser(uid) {
    state.ownerId = uid;
    state.providers = [];
    state.active = '';
    state.busy = false;
    state.actionError = '';
    state.status = 'idle';
    state.error = '';
    state.form = blankForm();
    state.del = blankDelete();
  }
  function ensureOwner() {
    var uid = currentUserId();
    if (state.ownerId !== uid) { resetForUser(uid); return true; }
    return false;
  }

  // ---------------- 加载 ----------------
  async function loadProviders(opts) {
    opts = opts || {};
    ensureOwner();
    if (!isAllowed()) {
      state.status = 'denied';
      state.providers = [];
      state.active = '';
      state.seq += 1;
      var v0 = q('#view');
      if (v0) { v0.innerHTML = deniedHtml(); }
      return;
    }
    var seq = ++state.seq;
    state.status = 'loading';
    if (opts.clearError !== false) { state.actionError = ''; }
    var v = q('#view');
    if (opts.force && v) { v.innerHTML = buildHtml(); }
    else if (q('#ai-view')) { paint(); }
    try {
      var data = await API.listProviders();
      if (seq !== state.seq) { return; }
      var env = normalizeEnvelope(data);
      var list = env.providers.slice();
      if (!env.hasList) { list = []; }
      if (!list.some(rawBuiltin)) { list.unshift(defaultBuiltin()); }
      state.providers = list;
      state.active = pickActive(env, list);
      state.status = 'ready';
      state.error = '';
    } catch (e) {
      if (seq !== state.seq) { return; }
      if (e && e.status === 403) {
        state.status = 'denied';
        state.providers = [];
        state.active = '';
        state.error = '';
      } else {
        state.status = 'error';
        state.error = (e && e.message) || 'AI 配置加载失败';
      }
    }
    if (seq === state.seq && q('#ai-view')) { paint(); }
  }
  function refresh() { return loadProviders(); }
  function dismissError() {
    state.actionError = '';
    if (q('#ai-view')) { paint(); }
  }

  // ---------------- 视图 ----------------
  function statusInfo() {
    var ap = findProvider(state.active);
    var activeLabel = state.active ? ('当前生效：' + state.active) : '未设置生效提供方';
    if (!ap) {
      return {
        state: 'missing', title: '未找到当前生效的提供方',
        sub: state.active ? '当前生效的接口（' + state.active + '）不在提供方列表中，AI 调用可能失败；请在下方重新选择提供方。'
          : '尚未设置当前生效的提供方，请在内置规则引擎或第三方接口中选择。',
        badges: ['需检查'], meta: [activeLabel]
      };
    }
    if (rawBuiltin(ap) || ap.kind === 'rule') {
      return {
        state: 'rule', title: ap.name || '内置规则引擎',
        sub: '当前使用内置规则引擎，不调用第三方模型；第三方接口未配置、已禁用或调用失败时也会自动回退到这里。',
        badges: ['内置规则', '当前生效'],
        meta: ['模型 ' + (ap.model || 'rule-v1'), '来源 内置规则引擎（只读）']
      };
    }
    var enabled = pEnabled(ap);
    var baseOk = !!(ap.base_url && String(ap.base_url).trim());
    var modelOk = !!(ap.model && String(ap.model).trim());
    var hasKey = pHasKey(ap);
    var meta = ['模型 ' + (ap.model || '未配置'), '来源 第三方接口', '密钥 ' + (hasKey ? '已保存' : '未配置')];
    if (!enabled) {
      return {
        state: 'disabled', title: ap.name || '第三方接口',
        sub: '当前生效的第三方接口已禁用，AI 将回退内置规则引擎。请启用该接口，或切换为内置规则引擎或其他可用接口。',
        badges: ['已禁用', '当前生效'], meta: meta
      };
    }
    if (!baseOk || !modelOk) {
      var missing = [];
      if (!baseOk) { missing.push('接口地址'); }
      if (!modelOk) { missing.push('模型名称'); }
      return {
        state: 'incomplete', title: ap.name || '第三方接口',
        sub: '当前生效的第三方接口配置不完整（缺少' + missing.join('、') + '），调用失败时会自动回退内置规则引擎。请编辑补全配置。',
        badges: ['配置不完整', '当前生效'], meta: meta
      };
    }
    if (!hasKey) {
      return {
        state: 'nokey', title: ap.name || '第三方接口',
        sub: '当前生效的第三方接口未配置 API Key；若该接口需要鉴权，调用将失败并自动回退内置规则引擎。请确认该接口是否允许无密钥访问。',
        badges: ['未配置密钥', '当前生效'], meta: meta
      };
    }
    return {
      state: 'llm', title: ap.name || '第三方接口',
      sub: '第三方模型接口已设为当前生效；若调用失败、超时或返回异常，将自动回退内置规则引擎。',
      badges: ['第三方模型', '当前生效'], meta: meta
    };
  }
  function headHtml() {
    var locked = state.busy || state.status === 'loading';
    return '<div class="ai-head"><p class="ai-lead">配置兼容 OpenAI 的第三方模型接口（<code>/chat/completions</code> 与 <code>/models</code>）。' +
      '未配置、已禁用或调用失败时自动回退内置规则引擎；API Key 仅保存在服务器，页面不回显、不写入本地存储，任何变更都会写入操作记录。</p>' +
      '<div class="ai-head-actions"><button type="button" class="btn" id="ai-refresh-btn" onclick="CH.aiSettings.refresh()"' + (locked ? ' disabled' : '') + '>' +
      (state.status === 'loading' ? '刷新中…' : '刷新') + '</button>' +
      '<button type="button" class="btn primary" id="ai-add-btn" onclick="CH.aiSettings.openForm()"' + (locked ? ' disabled' : '') + '>＋ 添加第三方接口</button></div></div>';
  }
  function statusCardHtml() {
    var s = statusInfo();
    var tags = s.badges.map(function (b) { return '<span class="badge ai-badge">' + esc(b) + '</span>'; }).join('');
    var meta = s.meta.map(function (m) { return '<span>' + esc(m) + '</span>'; }).join('');
    return '<section class="ai-status-card ai-status-' + esc(s.state) + '" data-active-id="' + esc(state.active) + '" data-state="' + esc(s.state) + '">' +
      '<span class="ai-status-icon">' + icon('ai-configs') + '</span>' +
      '<div class="ai-status-main"><div class="ai-status-eyebrow">当前 AI 生效方式</div>' +
      '<div class="ai-status-title">' + esc(s.title) + '</div>' +
      '<div class="ai-status-tags">' + tags + '</div>' +
      '<p class="ai-status-sub">' + esc(s.sub) + '</p>' +
      '<div class="ai-status-meta">' + meta + '</div></div></section>';
  }
  function badgesHtml(p, active) {
    var builtin = rawBuiltin(p);
    var enabled = pEnabled(p);
    var hasKey = pHasKey(p);
    var html = '';
    if (active) { html += '<span class="badge ai-badge-current">当前生效</span>'; }
    if (builtin) { html += '<span class="badge ai-badge-muted">内置</span>'; }
    html += enabled ? '<span class="badge ai-badge-on">已启用</span>' : '<span class="badge ai-badge-off">已禁用</span>';
    if (!builtin) {
      html += hasKey ? '<span class="badge ai-badge-key">已保存密钥</span>' : '<span class="badge ai-badge-nokey">未配置密钥</span>';
    }
    return html;
  }
  function providerCardHtml(p) {
    var builtin = rawBuiltin(p);
    var enabled = pEnabled(p);
    var active = String(p.id) === String(state.active);
    var locked = state.busy || state.status === 'loading';
    var hasKey = pHasKey(p);
    var idAttr = esc(p.id);
    var activateDisabled = locked || !enabled;
    var activateTitle = (!enabled) ? '请先启用该接口' : '';
    var actions = '';
    if (!active) {
      actions += '<button type="button" class="btn small" data-ai-action="activate" data-id="' + idAttr + '"' +
        (activateDisabled ? ' disabled' : '') + (activateTitle ? ' title="' + esc(activateTitle) + '"' : '') + '>设为当前</button>';
    }
    if (!builtin) {
      actions += '<button type="button" class="btn small" data-ai-action="edit" data-id="' + idAttr + '"' + (locked ? ' disabled' : '') + '>编辑</button>' +
        '<button type="button" class="btn small danger" data-ai-action="delete" data-id="' + idAttr + '"' + (locked ? ' disabled' : '') + '>删除</button>';
    }
    if (!actions && builtin) {
      actions = '<span class="ai-provider-note">内置规则引擎只读，不可编辑或删除</span>';
    }
    var kindText = builtin ? '内置规则引擎 · 只读，始终可用' : '第三方 LLM 接口 · 兼容 OpenAI';
    var baseText = builtin ? '—（内置规则，无需接口地址）' : (p.base_url || '未配置');
    var modelText = p.model || '未配置';
    var keyText = builtin ? '—（内置规则不需要密钥）' : (hasKey ? '已保存（不回显明文）' : '未配置');
    return '<article class="ai-provider' + (active ? ' is-active' : '') + (enabled ? '' : ' is-disabled') + '" data-provider-id="' + idAttr +
      '" data-provider-kind="' + (builtin ? 'rule' : 'llm') + '" data-active="' + active + '" data-enabled="' + enabled + '" data-has-key="' + hasKey + '">' +
      '<div class="ai-provider-head"><div class="ai-provider-ident"><span class="ai-provider-icon">' + icon('ai-configs') + '</span>' +
      '<div class="ai-provider-ident-main"><h3 class="ai-provider-name">' + esc(p.name || '未命名接口') + '</h3>' +
      '<p class="ai-provider-kind">' + esc(kindText) + '</p></div></div>' +
      '<div class="ai-tags">' + badgesHtml(p, active) + '</div></div>' +
      '<div class="ai-provider-meta">' +
      '<div class="ai-meta-wide"><span class="ai-meta-label">接口地址</span><span class="ai-meta-value ai-mono">' + esc(baseText) + '</span></div>' +
      '<div><span class="ai-meta-label">模型</span><span class="ai-meta-value ai-mono">' + esc(modelText) + '</span></div>' +
      '<div><span class="ai-meta-label">密钥</span><span class="ai-meta-value">' + esc(keyText) + '</span></div>' +
      '</div>' +
      '<div class="ai-provider-actions">' + actions + '</div></article>';
  }
  function buildHtml() {
    if (state.status === 'denied') { return deniedHtml(); }
    if (!state.providers.length && state.status === 'loading') {
      return '<div class="ai-view" id="ai-view"><div class="ai-state" role="status"><span class="ai-spinner" aria-hidden="true"></span>' +
        '<b>正在读取 AI 接口配置…</b><p>加载提供方与当前生效状态</p></div></div>';
    }
    if (!state.providers.length && state.status === 'error') {
      return '<div class="ai-view" id="ai-view"><div class="ai-state ai-state-error" role="alert"><span class="ai-state-icon">' + icon('ai-configs') + '</span>' +
        '<b>AI 配置加载失败</b><p>' + esc(state.error || '请稍后重试') + '</p>' +
        '<button type="button" class="btn primary" onclick="CH.aiSettings.refresh()">重新加载</button></div></div>';
    }
    var sorted = state.providers.slice().sort(function (a, b) {
      if (rawBuiltin(a) && !rawBuiltin(b)) { return -1; }
      if (!rawBuiltin(a) && rawBuiltin(b)) { return 1; }
      return 0;
    });
    var enabledCount = sorted.filter(pEnabled).length;
    var customCount = sorted.filter(function (p) { return !rawBuiltin(p); }).length;
    var html = '<div class="ai-view" id="ai-view">' + headHtml();
    if (state.status === 'error') {
      html += '<div class="ai-alert" role="alert"><span>加载失败：' + esc(state.error || '请稍后重试') + '</span>' +
        '<button type="button" class="btn small" onclick="CH.aiSettings.refresh()">重试</button></div>';
    }
    if (state.actionError) {
      html += '<div class="ai-alert ai-alert-action" role="alert"><span>' + esc(state.actionError) + '</span>' +
        '<button type="button" class="ai-alert-close" onclick="CH.aiSettings.dismissError()" aria-label="关闭">×</button></div>';
    }
    html += statusCardHtml();
    html += '<div class="ai-list-head"><h2>模型提供方</h2><span class="ai-count">共 ' + sorted.length + ' 个 · 启用 ' + enabledCount + ' 个</span></div>';
    html += '<div class="ai-providers">' + sorted.map(providerCardHtml).join('');
    if (!customCount) {
      html += '<div class="ai-empty-custom"><b>尚未添加第三方接口</b><p>当前使用内置规则引擎。点击右上角“添加第三方接口”，填写兼容 OpenAI 的接口地址、API Key 与模型，保存后可在列表中设为当前生效。</p></div>';
    }
    html += '</div>';
    html += '<p class="ai-footnote">密钥只保存在服务器，本页面不会回显、写入本地存储或输出到控制台。保存、切换生效接口等配置变更均写入操作记录；调用失败时自动回退内置规则引擎。</p>';
    return html + '</div>';
  }
  function paint() {
    if (!q('#ai-view')) { return; }
    var v = q('#view');
    if (!v) { return; }
    v.innerHTML = buildHtml();
  }
  function deniedHtml() {
    return '<div class="ai-view" id="ai-view"><div class="ai-state ai-state-denied" role="alert">' +
      '<span class="ai-state-icon">' + icon('ai-configs') + '</span><b>无 AI 配置权限</b>' +
      '<p>仅超级管理员可以配置第三方模型接口。当前账号没有访问权限。</p></div></div>';
  }

  // ---------------- 设为当前 ----------------
  async function activate(id) {
    if (!isAllowed()) { toast('仅超级管理员可配置 AI 接口'); return; }
    if (state.busy || state.status === 'loading') { return; }
    ensureOwner();
    var p = findProvider(id);
    if (!p) { toast('提供方不存在，请刷新列表'); return; }
    if (String(p.id) === String(state.active)) { return; }
    if (!pEnabled(p)) { toast('请先启用该接口，再设为当前生效'); return; }
    state.busy = true;
    state.actionError = '';
    if (q('#ai-view')) { paint(); }
    try {
      var body = { providers: state.providers.map(payloadProvider), active: String(p.id) };
      var res = await API.saveProviders(body);
      state.busy = false;
      var applied = applyEnvelope(res, String(p.id));
      toast('已将“' + (p.name || '该接口') + '”设为当前生效');
      if (applied) {
        state.status = 'ready';
        if (q('#ai-view')) { paint(); }
      } else {
        await loadProviders();
      }
    } catch (e) {
      state.busy = false;
      state.actionError = '切换生效接口失败：' + ((e && e.message) || '请稍后重试');
      if (q('#ai-view')) { paint(); }
      toast(state.actionError);
    }
  }

  // ---------------- 添加 / 编辑表单 ----------------
  function formError(msg) {
    var el = q('#ai-form-error');
    if (!el) { return; }
    if (msg) { el.textContent = String(msg); el.hidden = false; el.classList.remove('hidden'); }
    else { el.textContent = ''; el.hidden = true; el.classList.add('hidden'); }
  }
  function failForm(msg, selector) {
    formError(msg);
    var el = selector ? q(selector) : null;
    if (el && el.focus) { try { el.focus(); } catch (e) { /* ignore */ } }
  }
  function syncFormButtons(f) {
    if (!f) { return; }
    var submit = q('#ai-form-submit');
    if (submit) {
      submit.disabled = !!(f.saving || f.fetching);
      submit.textContent = f.saving ? '保存中…' : '保存';
    }
    var fetchBtn = q('#ai-fetch-models');
    if (fetchBtn) {
      fetchBtn.disabled = !!(f.saving || f.fetching);
      fetchBtn.textContent = f.fetching ? '拉取中…' : '拉取模型列表';
    }
    var cancel = q('#ai-form-cancel');
    if (cancel) { cancel.disabled = !!f.saving; }
  }
  function modelAreaHtml(f, currentModel) {
    if (f.fetching) {
      return '<p class="ai-models-msg" role="status">正在拉取模型列表…</p>';
    }
    if (f.fetchState === 'error') {
      return '<p class="ai-models-msg ai-models-error" id="ai-models-error" role="alert">' + esc(f.fetchError || '拉取模型列表失败') + '</p>' +
        '<p class="ai-hint">可检查接口地址与 API Key 后重试，或直接手动输入模型名称。</p>';
    }
    if (f.fetchState === 'success') {
      if (!f.models.length) {
        return '<p class="ai-models-msg ai-models-warn" id="ai-models-empty">未返回模型，可手动输入模型名称，或检查接口地址与密钥后重新拉取。</p>';
      }
      var picked = String(currentModel || '');
      var opts = '<option value="">选择模型（共 ' + f.models.length + ' 个）</option>';
      f.models.forEach(function (m) {
        opts += '<option value="' + esc(m) + '"' + (m === picked ? ' selected' : '') + '>' + esc(m) + '</option>';
      });
      return '<div class="ai-model-pick-row"><label class="ai-model-pick-label" for="ai-f-model-pick">模型列表</label>' +
        '<select id="ai-f-model-pick" class="input" data-model-count="' + f.models.length + '" onchange="CH.aiSettings.onPickModel(this.value)">' + opts + '</select></div>' +
        '<p class="ai-models-msg ai-models-ok" id="ai-models-status">已获取 ' + f.models.length + ' 个模型，可直接选择，也可在输入框中手动修改。</p>';
    }
    return '<p class="ai-hint" id="ai-models-hint">可手动输入模型名称；也可填写接口地址与 API Key 后点击“拉取模型列表”。</p>';
  }
  function updateModelArea() {
    var f = state.form;
    if (!f) { return; }
    var area = q('#ai-models-area');
    if (!area) { return; }
    var modelEl = q('#ai-f-model');
    area.innerHTML = modelAreaHtml(f, modelEl ? modelEl.value : '');
    syncFormButtons(f);
  }
  function onFormSourceChange() {
    var f = state.form;
    if (!f || !q('.ai-form-modal')) { return; }
    f.fetchNonce = (f.fetchNonce || 0) + 1;
    var dirty = f.fetching || f.fetchState !== 'idle' || f.models.length > 0 || f.fetchError;
    if (dirty) {
      f.fetching = false;
      f.fetchState = 'idle';
      f.fetchError = '';
      f.models = [];
      updateModelArea();
    }
    if (f.saving) { syncFormButtons(f); }
  }
  function onPickModel(value) {
    var input = q('#ai-f-model');
    if (input && value) {
      input.value = value;
      formError('');
    }
  }
  function formBodyHtml(p, f) {
    var builtin = false;
    var name = p ? (p.name || '') : '';
    var base = p ? (p.base_url || '') : '';
    var model = p ? (p.model || '') : '';
    var enabled = p ? pEnabled(p) : true;
    var hasKey = !!(f && f.hasKey);
    var keyPlaceholder = hasKey ? '已保存密钥，留空保持不变' : (p ? '未配置密钥，可留空' : '可选；接口无需鉴权时可留空');
    var keyFlag = hasKey
      ? '<span class="ai-key-flag is-on">已保存密钥（不回显）</span>'
      : '<span class="ai-key-flag">未配置密钥</span>';
    return '<div class="ai-form">' +
      '<div class="ai-form-note">' + (p
        ? '修改接口名称、地址、密钥、模型或启用状态；未填写新密钥时保持服务器上已保存的密钥。'
        : '添加一个新的第三方模型接口；保存后可在提供方列表中“设为当前”才会参与 AI 研判。') +
      '未配置或调用失败时自动回退内置规则引擎。</div>' +
      '<label class="field"><span>名称 *</span><input class="input" id="ai-f-name" autocomplete="off" value="' + esc(name) +
      '" placeholder="例如：校园 AI 网关" /></label>' +
      '<label class="field"><span>接口地址 base_url *</span><input class="input" id="ai-f-base" autocomplete="off" spellcheck="false" value="' + esc(base) +
      '" placeholder="请输入服务方提供的接口地址" oninput="CH.aiSettings.onFormSourceChange()" /></label>' +
      '<label class="field"><span>API Key ' + keyFlag + '</span><input class="input" id="ai-f-key" type="password" autocomplete="new-password" spellcheck="false" value="" placeholder="' + esc(keyPlaceholder) +
      '" oninput="CH.aiSettings.onFormSourceChange()" /><small class="ai-hint">仅提交到服务器保存，不回显明文、不写入本地存储、不输出到控制台。留空' + (hasKey ? '保持已保存密钥' : '表示不配置密钥') + '。</small></label>' +
      '<div class="field"><span>模型名称 *</span><div class="ai-model-row"><input class="input" id="ai-f-model" autocomplete="off" spellcheck="false" value="' + esc(model) +
      '" placeholder="例如：gpt-4o-mini" /><button type="button" class="btn" id="ai-fetch-models" onclick="CH.aiSettings.fetchModels()">拉取模型列表</button></div>' +
      '<div id="ai-models-area" class="ai-models-area">' + modelAreaHtml(f || {}, model) + '</div></div>' +
      '<label class="ai-check"><input type="checkbox" id="ai-f-enabled"' + (enabled ? ' checked' : '') + ' /> 启用该接口</label>' +
      '<div id="ai-form-error" class="ai-inline-error" role="alert" hidden></div>' +
      '</div>';
  }
  function formFooterHtml() {
    return '<button type="button" class="btn" id="ai-form-cancel" onclick="CH.aiSettings.closeForm()">取消</button>' +
      '<button type="button" class="btn primary" id="ai-form-submit" onclick="CH.aiSettings.saveForm()">保存</button>';
  }
  function openForm(id) {
    if (!isAllowed()) { toast('仅超级管理员可配置 AI 接口'); return; }
    ensureOwner();
    if (state.busy) { return; }
    if (q('.ai-form-modal') || q('.ai-delete-modal')) { return; }
    var p = null;
    if (id !== undefined && id !== null && id !== '') {
      p = findProvider(id);
      if (!p) { toast('提供方不存在，请刷新列表'); return; }
      if (rawBuiltin(p)) { toast('内置规则引擎只读，不可编辑'); return; }
    }
    var f = blankForm();
    f.mode = p ? 'edit' : 'create';
    f.id = p ? String(p.id) : '';
    f.hasKey = p ? pHasKey(p) : false;
    state.form = f;
    f.token = modalOpen(p ? '编辑第三方接口' : '添加第三方接口', formBodyHtml(p, f), formFooterHtml(), 'ai-form-modal');
    if (!f.token) { toast('弹窗组件不可用，请刷新页面后重试'); return; }
    syncFormButtons(f);
    var nameEl = q('#ai-f-name');
    if (nameEl && nameEl.focus) { try { nameEl.focus(); } catch (e) { /* ignore */ } }
  }
  function closeForm() {
    state.form = blankForm();
    modalClose();
  }
  function normalizeModels(res) {
    var arr = [];
    if (Array.isArray(res)) { arr = res; }
    else if (res && typeof res === 'object') {
      if (Array.isArray(res.models)) { arr = res.models; }
      else if (Array.isArray(res.items)) { arr = res.items; }
      else if (Array.isArray(res.data)) { arr = res.data; }
    }
    var out = [];
    var seen = {};
    arr.forEach(function (item) {
      var s = '';
      if (typeof item === 'string') { s = item; }
      else if (item && typeof item === 'object') {
        s = item.id || item.name || item.model || item.value || '';
      }
      s = String(s == null ? '' : s).trim();
      if (s && !seen[s]) { seen[s] = 1; out.push(s); }
    });
    return out;
  }
  async function fetchModels() {
    var f = state.form;
    if (!f || f.fetching || f.saving || !q('.ai-form-modal')) { return; }
    if (!isAllowed()) { toast('仅超级管理员可配置 AI 接口'); return; }
    var baseEl = q('#ai-f-base');
    var keyEl = q('#ai-f-key');
    var base = baseEl ? String(baseEl.value || '').trim() : '';
    var key = keyEl ? String(keyEl.value || '') : '';
    if (!base || !validBaseUrl(base)) {
      failForm('请先填写有效的 HTTP 或 HTTPS 接口地址', '#ai-f-base');
      return;
    }
    formError('');
    var body = {};
    if (f.mode === 'edit' && f.id) { body.provider_id = f.id; }
    body.base_url = base;
    if (key.trim()) { body.api_key = key.trim(); }
    var nonce = (f.fetchNonce || 0) + 1;
    f.fetchNonce = nonce;
    f.fetching = true;
    f.fetchState = 'loading';
    f.fetchError = '';
    f.models = [];
    updateModelArea();
    try {
      var res = await API.fetchProviderModels(body);
      if (state.form !== f || f.fetchNonce !== nonce) { return; }
      f.fetching = false;
      f.models = normalizeModels(res);
      f.fetchState = 'success';
      f.fetchError = '';
      updateModelArea();
    } catch (e) {
      if (state.form !== f || f.fetchNonce !== nonce) { return; }
      f.fetching = false;
      f.fetchState = 'error';
      f.fetchError = (e && e.message) || '拉取模型列表失败';
      updateModelArea();
    }
  }
  async function saveForm() {
    var f = state.form;
    if (!f || f.saving || f.fetching || !q('.ai-form-modal')) { return; }
    if (!isAllowed()) { toast('仅超级管理员可配置 AI 接口'); return; }
    var nameEl = q('#ai-f-name');
    var baseEl = q('#ai-f-base');
    var keyEl = q('#ai-f-key');
    var modelEl = q('#ai-f-model');
    var enabledEl = q('#ai-f-enabled');
    var name = nameEl ? String(nameEl.value || '').trim() : '';
    var base = baseEl ? String(baseEl.value || '').trim() : '';
    var key = keyEl ? String(keyEl.value || '').trim() : '';
    var model = modelEl ? String(modelEl.value || '').trim() : '';
    var enabled = !!(enabledEl && enabledEl.checked);
    if (!name) { failForm('请填写接口名称', '#ai-f-name'); return; }
    if (!base) { failForm('请填写接口地址', '#ai-f-base'); return; }
    if (!validBaseUrl(base)) { failForm('接口地址格式不正确，请使用 HTTP 或 HTTPS 协议', '#ai-f-base'); return; }
    if (!model) { failForm('请填写模型名称，可点击“拉取模型列表”后选择', '#ai-f-model'); return; }
    var editing = f.mode === 'edit';
    var fields = { name: name, base_url: base, model: model, enabled: enabled };
    var list = state.providers.map(function (p) {
      if (editing && String(p.id) === String(f.id)) { return newProviderPayload(fields, key, p.id); }
      return payloadProvider(p);
    });
    if (!editing) { list.push(newProviderPayload(fields, key, '')); }
    var active = activeFor(list, state.active);
    var body = { providers: list, active: active };
    formError('');
    f.saving = true;
    syncFormButtons(f);
    try {
      var res = await API.saveProviders(body);
      var still = state.form === f;
      if (still) {
        f.saving = false;
        if (q('.ai-form-modal')) {
          state.form = blankForm();
          modalClose();
        } else {
          state.form = blankForm();
        }
      }
      toast(editing ? '接口配置已保存' : '第三方接口已添加');
      var applied = applyEnvelope(res, active);
      if (applied) {
        state.status = 'ready';
        if (q('#ai-view')) { paint(); }
      } else {
        await loadProviders();
      }
    } catch (e) {
      var msg = (e && e.message) || '请稍后重试';
      if (state.form === f) {
        f.saving = false;
        if (q('.ai-form-modal')) {
          syncFormButtons(f);
          formError('保存失败：' + msg);
        } else {
          state.form = blankForm();
          toast('保存失败：' + msg);
        }
      } else {
        toast('保存失败：' + msg);
      }
    }
  }

  // ---------------- 删除 ----------------
  function syncDeleteButtons(d) {
    var submit = q('#ai-delete-submit');
    if (submit) {
      submit.disabled = !!d.busy;
      submit.textContent = d.busy ? '删除中…' : '确认删除';
    }
    var cancel = q('#ai-delete-cancel');
    if (cancel) { cancel.disabled = !!d.busy; }
    var err = q('#ai-delete-error');
    if (err) {
      if (d.error) { err.textContent = d.error; err.hidden = false; err.classList.remove('hidden'); }
      else { err.textContent = ''; err.hidden = true; err.classList.add('hidden'); }
    }
  }
  function openDelete(id) {
    if (!isAllowed()) { toast('仅超级管理员可配置 AI 接口'); return; }
    ensureOwner();
    if (state.busy) { return; }
    var p = findProvider(id);
    if (!p) { toast('提供方不存在，请刷新列表'); return; }
    if (rawBuiltin(p)) { toast('内置规则引擎不可删除'); return; }
    if (q('.ai-form-modal') || q('.ai-delete-modal')) { return; }
    var d = blankDelete();
    d.id = String(p.id);
    state.del = d;
    var isActive = String(state.active) === d.id;
    var body = '<div class="ai-confirm">将删除第三方接口 <b>' + esc(p.name || '未命名接口') + '</b>（' + esc(p.base_url || '未配置接口地址') + '）。</div>' +
      (isActive ? '<div class="ai-confirm-warn">该接口当前正在生效，删除后会自动回退到内置规则引擎。</div>' : '<p class="ai-hint">删除后该接口配置与已保存的密钥将从服务器移除，无法恢复。</p>') +
      '<div id="ai-delete-error" class="ai-inline-error" role="alert" hidden></div>';
    var footer = '<button type="button" class="btn" id="ai-delete-cancel" onclick="CH.aiSettings.closeDelete()">取消</button>' +
      '<button type="button" class="btn danger" id="ai-delete-submit" onclick="CH.aiSettings.confirmDelete()">确认删除</button>';
    d.token = modalOpen('删除第三方接口', body, footer, 'ai-delete-modal');
  }
  function closeDelete() {
    state.del = blankDelete();
    modalClose();
  }
  async function confirmDelete() {
    var d = state.del;
    if (!d || !d.id || d.busy) { return; }
    if (!isAllowed()) { toast('仅超级管理员可配置 AI 接口'); return; }
    var p = findProvider(d.id);
    if (!p) {
      if (q('.ai-delete-modal')) { closeDelete(); }
      toast('提供方不存在，可能已被删除');
      return;
    }
    d.busy = true;
    d.error = '';
    syncDeleteButtons(d);
    try {
      var list = state.providers.filter(function (x) { return String(x.id) !== d.id; }).map(payloadProvider);
      var nextActive = String(state.active) === d.id ? builtinIdOf() : state.active;
      nextActive = activeFor(list, nextActive);
      var res = await API.saveProviders({ providers: list, active: nextActive });
      var applied = applyEnvelope(res, nextActive);
      if (state.del === d) {
        state.del = blankDelete();
        if (q('.ai-delete-modal')) { modalClose(); }
      }
      toast('已删除接口“' + (p.name || '') + '”');
      if (applied) {
        state.status = 'ready';
        if (q('#ai-view')) { paint(); }
      } else {
        await loadProviders();
      }
    } catch (e) {
      var msg = (e && e.message) || '请稍后重试';
      if (state.del === d) {
        d.busy = false;
        if (q('.ai-delete-modal')) {
          d.error = '删除失败：' + msg;
          syncDeleteButtons(d);
        } else {
          state.del = blankDelete();
          state.actionError = '删除失败：' + msg;
          if (q('#ai-view')) { paint(); }
        }
      } else {
        state.actionError = '删除失败：' + msg;
        if (q('#ai-view')) { paint(); }
      }
      toast('删除失败：' + msg);
    }
  }

  // ---------------- 事件委托（提供方卡片按钮） ----------------
  document.addEventListener('click', function (ev) {
    var t = (ev.target && ev.target.closest) ? ev.target.closest('[data-ai-action]') : null;
    if (!t || !t.closest('.ai-view')) { return; }
    var action = t.getAttribute('data-ai-action');
    var id = t.getAttribute('data-id') || '';
    if (action === 'activate') { activate(id); }
    else if (action === 'edit') { openForm(id); }
    else if (action === 'delete') { openDelete(id); }
  });
  document.addEventListener('input', function (ev) {
    if (ev.target && ev.target.closest && ev.target.closest('.ai-form-modal')) { formError(''); }
  });
  document.addEventListener('change', function (ev) {
    if (ev.target && ev.target.closest && ev.target.closest('.ai-form-modal')) { formError(''); }
  });

  // ---------------- 入口 ----------------
  function show(tab) {
    state.tab = 'ai-configs';
    ensureOwner();
    var v = q('#view');
    if (!v) { return; }
    var c = v.closest ? v.closest('.container') : null;
    if (c) { c.classList.add('adm-wide'); }
    if (CH.admin && CH.admin.state) { CH.admin.state.activeTab = 'ai-configs'; }
    state.actionError = '';
    if (!isAllowed()) {
      state.status = 'denied';
      state.providers = [];
      state.active = '';
      state.seq += 1;
      v.innerHTML = deniedHtml();
      return;
    }
    loadProviders({ force: true });
  }

  CH.aiSettings = {
    show: show,
    state: state,
    refresh: refresh,
    dismissError: dismissError,
    openForm: openForm,
    closeForm: closeForm,
    onFormSourceChange: onFormSourceChange,
    fetchModels: fetchModels,
    onPickModel: onPickModel,
    saveForm: saveForm,
    activate: activate,
    openDelete: openDelete,
    closeDelete: closeDelete,
    confirmDelete: confirmDelete
  };
})();
