/* API 客户端，挂载到 window.CH.api。登录后的业务请求使用 Bearer 令牌。 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  // 浏览器默认使用页面同源；桌面端可在加载脚本前指定服务源。
  var backend = typeof window.CH_BACKEND === 'string' ? window.CH_BACKEND.trim().replace(/\/$/, '') : '';
  var unauthorizedHandler = null;
  CH.state = CH.state || { userId: 0, user: null, token: '', expiresAt: '' };
  if (typeof CH.state.token !== 'string') { CH.state.token = ''; }

  function origin() { return backend || location.origin; }

  function assetUrl(p) {
    if (!p) { return ''; }
    if (/^https?:\/\//i.test(p)) { return p; }
    return backend + (p.charAt(0) === '/' ? p : '/' + p);
  }

  function setBackend(url) {
    if (!url) { return; }
    if (CH.sensorAccess) { CH.sensorAccess.reset(); }
    backend = String(url).trim().replace(/\/$/, '');
  }

  function setUnauthorizedHandler(fn) {
    unauthorizedHandler = typeof fn === 'function' ? fn : null;
  }

  function setSession(user, token, expiresAt) {
    if (CH.sensorAccess) { CH.sensorAccess.reset(); }
    CH.state.user = user || null;
    CH.state.userId = (user && user.id) ? user.id : 0;
    CH.state.token = token || '';
    CH.state.expiresAt = expiresAt || '';
  }

  function clearSession() {
    if (CH.sensorAccess) { CH.sensorAccess.reset(); }
    CH.state.user = null;
    CH.state.userId = 0;
    CH.state.token = '';
    CH.state.expiresAt = '';
  }

  async function req(method, path, body, options) {
    options = options || {};
    var token = options.noAuth ? '' : CH.state.token;
    var baseUrl = backend + '/api/v1';
    var headers = {};
    if (token) { headers['Authorization'] = 'Bearer ' + token; }
    var payload = null;
    if (body instanceof FormData) {
      payload = body;
    } else if (body !== undefined && body !== null) {
      headers['Content-Type'] = 'application/json';
      payload = JSON.stringify(body);
    }
    var resp;
    try {
      resp = await fetch(baseUrl + path, {
        method: method, headers: headers, body: payload, signal: options.signal, cache: options.cache
      });
    } catch (e) {
      throw new Error('网络连接失败，请确认后端服务已启动');
    }
    var text = await resp.text();
    var env;
    try { env = JSON.parse(text); } catch (e) { env = { message: '服务返回异常（HTTP ' + resp.status + '）' }; }
    if (resp.status === 401) {
      var msg = (env && env.message) || '登录已失效，请重新登录';
      var isCredError = env && env.code === 40110;
      if (!isCredError && token && token === CH.state.token && unauthorizedHandler) {
        try { unauthorizedHandler(msg); } catch (e) { /* ignore */ }
      }
      throw new Error(msg);
    }
    if (!resp.ok || !env || env.code !== 0) {
      var error = new Error((env && env.message) || '请求失败');
      error.status = resp.status;
      error.code = env && env.code;
      throw error;
    }
    return env.data;
  }

  function query(obj) {
    var parts = [];
    Object.keys(obj).forEach(function (k) {
      var v = obj[k];
      if (v !== undefined && v !== null && v !== '') { parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v)); }
    });
    return parts.length ? ('?' + parts.join('&')) : '';
  }

  CH.api = {
    req: req,
    get: function (p) { return req('GET', p); },
    post: function (p, b) { return req('POST', p, b); },
    patch: function (p, b) { return req('PATCH', p, b); },
    origin: origin,
    assetUrl: assetUrl,
    setBackend: setBackend,
    setUnauthorizedHandler: setUnauthorizedHandler,
    setSession: setSession,
    clearSession: clearSession,
    getToken: function () { return CH.state.token || ''; },
    authLogin: function (username, password) {
      return req('POST', '/auth/login', { username: username, password: password }, { noAuth: true });
    },
    authLogout: function () { return req('POST', '/auth/logout', null); },
    authMe: function () { return req('GET', '/auth/me'); },
    overview: function () { return req('GET', '/dashboard/overview'); },
    listUsers: function () { return req('GET', '/users'); },
    listAdminUsers: function () { return req('GET', '/admin/users'); },
    listAccountGroups: function () { return req('GET', '/admin/account-groups'); },
    createAdminUser: function (body) { return req('POST', '/admin/users', body); },
    updateAdminUser: function (id, body) { return req('PATCH', '/admin/users/' + id, body); },
    deleteAdminUser: function (id) { return req('DELETE', '/admin/users/' + id); },
    // 操作记录（留痕）：按范围检索 + 筛选选项
    auditSearch: function (params) { return req('GET', '/admin/audit/search' + query(params || {})); },
    auditOptions: function () { return req('GET', '/admin/audit/options'); },
    // 日志设置 / 归档 / 手动维护（仅超管）
    auditSettings: function () { return req('GET', '/admin/audit/settings'); },
    updateAuditSettings: function (body) { return req('PUT', '/admin/audit/settings', body); },
    auditMaintenance: function (body) { return req('POST', '/admin/audit/maintenance', body || {}); },
    listAuditArchives: function () { return req('GET', '/admin/audit/archives'); },
    listBuildings: function () { return req('GET', '/buildings'); },
    // 传感器：阈值权限独立于常规点位管理权限，账号名单仅超级管理员可见。
    listSensors: function (params) { return req('GET', '/sensors' + query(params || {})); },
    sensorThresholdAccess: function (signal) {
      return req('GET', '/sensors/threshold-access', null, { signal: signal, cache: 'no-store' });
    },
    setSensorThresholdAccess: function (userId, granted) {
      return req('PUT', '/sensors/threshold-access/' + userId, { granted: granted });
    },
    sensorReadings: function (id, limit) { return req('GET', '/sensors/' + id + '/readings' + query({ limit: limit || 20 })); },
    createSensor: function (body) { return req('POST', '/sensors', body); },
    updateSensor: function (id, body) { return req('PATCH', '/sensors/' + id, body); },
    deleteSensor: function (id) { return req('DELETE', '/sensors/' + id); },
    simulateSensor: function (id, body) { return req('POST', '/sensors/' + id + '/simulate', body || {}); },
    simulateSensors: function (body) { return req('POST', '/sensors/simulate', body || {}); },
    // AI 第三方模型接口配置（仅超管）
    listProviders: function () { return req('GET', '/admin/providers'); },
    saveProviders: function (body) { return req('PUT', '/admin/providers', body); },
    fetchProviderModels: function (body) { return req('POST', '/admin/providers/models', body || {}); },
    listHazards: function (q) { return req('GET', '/hazards' + query(q)); },
    detail: function (id) { return req('GET', '/hazards/' + id); },
    createHazard: function (fd) { return req('POST', '/hazards', fd); },
    accept: function (id, op) { return req('POST', '/hazards/' + id + '/accept', { operator_id: op }); },
    submitRectify: function (id, fd) { return req('POST', '/hazards/' + id + '/submit', fd); },
    review: function (id, op, decision, remark) { return req('POST', '/hazards/' + id + '/review', { operator_id: op, decision: decision, remark: remark || '' }); },
    dispatch: function (id, b) { return req('POST', '/hazards/' + id + '/dispatch', b); },
    comment: function (id, actor, content) { return req('POST', '/hazards/' + id + '/comments', { actor_id: actor, content: content }); },
    returnHazard: function (id, op, reason) { return req('POST', '/hazards/' + id + '/return', { operator_id: op, reason: reason }); },
    withdraw: function (id, op) { return req('POST', '/hazards/' + id + '/withdraw', { operator_id: op }); },
    resubmit: function (id, fd) { return req('POST', '/hazards/' + id + '/resubmit', fd); },
    guidance: function (id, operation, useModel) { return req('POST', '/hazards/' + id + '/guidance', { operation: operation, use_model: !!useModel }); },
    // 事件优先级 / 督办 / 问责
    setPriority: function (id, body) { return req('PATCH', '/hazards/' + id + '/priority', body); },
    supervise: function (id, body) { return req('POST', '/hazards/' + id + '/supervise', body); },
    listAccountability: function (status) { return req('GET', '/admin/accountability' + query({ status: status || '' })); },
    decideAccountability: function (id, body) { return req('POST', '/admin/accountability/' + id + '/decide', body); },
    supervisionOverdue: function () { return req('GET', '/admin/supervision/overdue'); },
    notifications: function (uid) { return req('GET', '/notifications?user_id=' + uid); },
    readHazardNotifications: function (id) { return req('POST', '/notifications/hazard/' + id + '/read'); },
    readNotification: function (uid, nid) { return req('POST', '/notifications/' + nid + '/read', null); },
    // 人工复核：发起（非纯复核员）/ 队列与决策（复核员优先，无复核员则主管，超管兜底）
    reviewRequest: function (id, requesterId, reason) { return req('POST', '/hazards/' + id + '/review-request', { requester_id: requesterId, reason: reason || '' }); },
    listReviews: function (status) { return req('GET', '/admin/reviews' + query({ status: status || '' })); },
    decideReview: function (id, body) { return req('POST', '/admin/reviews/' + id + '/decide', body); },
    assistantChat: function (payload) { return req('POST', '/assistant/chat', payload); },
    assistantExecute: function (payload) { return req('POST', '/assistant/execute', payload); }
  };
})();
