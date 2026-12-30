/* 三端统一 AI 助手（网页版/桌面版复用；零构建，挂载 window.CH.assistant）
 * 入口：挂载到 document.body 的悬浮按钮（登录后显示、未登录隐藏）
 * 能力：/assistant/chat 问答（LLM 优先 + 规则兜底）、多轮会话、确认卡片执行 /assistant/execute
 * 会话仅存当前页面内存，不落库；退出/切换账号由 app.js 调用 reset() 清空。
 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  var WELCOME = '你好，我是校园 AI 助手。可以问我：待处理有多少、高危事件、某楼栋隐患、超期情况等；' +
    '也可以让我协助：上报人「帮我上报：3实验楼二楼消防通道堆放纸箱」，管理员「把 XJ-20261223-0006 派给处置员06」。请核对确认卡，点击「确认执行」才会提交。';
  var CHIPS = ['待处理有多少', '高危事件', '最近超期情况', '体育馆隐患'];
  var PLACEHOLDER = '输入问题，或描述要办理的操作…';
  var state = {
    mounted: false, open: false, session: null,
    messages: [], history: [], pending: null, busy: false, sending: false, retryText: ''
  };
  var els = { fab: null, panel: null, messages: null, input: null, send: null, close: null };

  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }

  function currentUser() {
    return (CH.state && CH.state.user) ? CH.state.user : null;
  }

  function loggedIn() {
    return !!(CH.state && CH.state.token && CH.state.user && CH.state.user.id);
  }

  // 同一账号重新登录也属于新会话。旧请求的成功、失败都不能改动当前卡片或输入框。
  function active(session) {
    return session && state.session === session && loggedIn() &&
      session.userId === currentUser().id && session.token === CH.state.token;
  }

  function newRequestId() {
    return 'req-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  }

  function welcomeMessage() {
    return { role: 'assistant', text: WELCOME, degraded: false, error: false, welcome: true };
  }

  function ensureDom() {
    if (state.mounted) { return; }

    var fab = document.createElement('button');
    fab.id = 'ch-assistant-fab';
    fab.type = 'button';
    fab.className = 'assistant-fab hidden';
    fab.innerHTML = CH.icon('chat') + '<span>AI 助手</span>';
    fab.addEventListener('click', toggle);
    document.body.appendChild(fab);
    els.fab = fab;

    var panel = document.createElement('div');
    panel.id = 'ch-assistant-panel';
    panel.className = 'assistant-panel hidden';
    panel.innerHTML =
      '<div class="assistant-head">' +
        '<div class="assistant-head-title">' +
          CH.icon('chat') + '<b>AI 助手</b>' +
        '</div>' +
        '<button type="button" class="assistant-close" id="ch-assistant-close" aria-label="关闭">×</button>' +
      '</div>' +
      '<div class="assistant-messages" id="ch-assistant-messages" style="overflow-wrap:anywhere"></div>' +
      '<div class="assistant-chips" id="ch-assistant-chips"></div>' +
      '<div class="assistant-inputbar">' +
        '<input class="assistant-input" id="ch-assistant-input" type="text" autocomplete="off" ' +
          'placeholder="' + PLACEHOLDER + '" />' +
        '<button type="button" class="btn primary assistant-send" id="ch-assistant-send">发送</button>' +
      '</div>';
    document.body.appendChild(panel);
    els.panel = panel;
    els.messages = panel.querySelector('#ch-assistant-messages');
    els.input = panel.querySelector('#ch-assistant-input');
    els.send = panel.querySelector('#ch-assistant-send');
    els.close = panel.querySelector('#ch-assistant-close');

    els.close.addEventListener('click', close);
    els.send.addEventListener('click', function () { send(els.input.value); });
    els.input.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && !ev.isComposing && ev.keyCode !== 229) {
        ev.preventDefault(); send(els.input.value);
      }
    });
    els.input.addEventListener('input', function () { els.input.setCustomValidity(''); });

    var chipsWrap = panel.querySelector('#ch-assistant-chips');
    CHIPS.forEach(function (c) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'assistant-chip';
      b.textContent = c;
      b.addEventListener('click', function () { send(c, true); });
      chipsWrap.appendChild(b);
    });

    state.mounted = true;
  }

  function updateVisibility() {
    if (!els.fab) { return; }
    if (loggedIn()) {
      els.fab.classList.remove('hidden');
    } else {
      els.fab.classList.add('hidden');
      state.open = false;
      if (els.panel) { els.panel.classList.add('hidden'); }
    }
  }

  function mount() {
    ensureDom();
    if (!active(state.session)) { reset(); }
    updateVisibility();
    render();
  }

  function reset() {
    state.session = loggedIn() ? { userId: currentUser().id, token: CH.state.token } : null;
    state.messages = [welcomeMessage()];
    state.history = [];
    state.pending = null;
    state.retryText = '';
    state.busy = false;
    state.sending = false;
    state.open = false;
    if (els.input) { els.input.value = ''; els.input.setCustomValidity(''); }
    if (els.panel) { els.panel.classList.add('hidden'); }
    render();
  }

  function open() {
    if (!loggedIn()) { return; }
    if (state.open) { return; }
    toggle();
  }

  function close() {
    state.open = false;
    if (els.panel) { els.panel.classList.add('hidden'); }
  }

  function toggle() {
    if (!loggedIn()) { return; }
    state.open = !state.open;
    if (!els.panel) { return; }
    if (state.open) {
      els.panel.classList.remove('hidden');
      render();
      scrollBottom();
      if (els.input) { els.input.focus(); }
    } else {
      els.panel.classList.add('hidden');
    }
  }

  function scrollBottom() {
    if (els.messages) { els.messages.scrollTop = els.messages.scrollHeight; }
  }

  function pushHistory(role, text) {
    // 保留界面上的完整回答，只限制传给下一轮的历史（按 Unicode 字符计）。
    state.history.push({ role: role, text: Array.from(text).slice(0, 2000).join('') });
    while (state.history.length > 20) { state.history.shift(); }
  }

  function positiveInt(value) { return Number.isSafeInteger(value) && value > 0; }

  // 只接受已支持的明确提议，卡片和首次提交/重试共享同一份参数快照。
  function prepareAction(a, userId) {
    var payload = { user_id: userId, type: a.type, request_id: newRequestId() };
    function field(value) { return typeof value === 'string' ? value.trim() : ''; }
    if (a.type === 'create_report') {
      payload.building_id = a.building_id;
      payload.description = field(a.description);
      payload.location_detail = field(a.location_detail);
      if (!positiveInt(payload.building_id) || !payload.description || Array.from(payload.description).length > 200 ||
          Array.from(payload.location_detail).length > 100) {
        return { error: '请核对楼栋，并提供 1–200 字隐患描述、最多 100 字的位置补充。' };
      }
    } else if (a.type === 'dispatch') {
      if (CH.perm && !CH.perm.can('can_dispatch')) { return { error: '当前账号没有派单权限。' }; }
      payload.hazard_id = a.hazard_id;
      payload.assignee_id = a.assignee_id;
      payload.department = field(a.department);
      payload.deadline_hours = a.deadline_hours == null ? 24 : a.deadline_hours;
      payload.remark = field(a.remark);
      if (!positiveInt(payload.hazard_id) || !positiveInt(payload.assignee_id) || !positiveInt(payload.deadline_hours) ||
          payload.deadline_hours > 720 || Array.from(payload.department).length > 50 || Array.from(payload.remark).length > 200) {
        return { error: '请核对事件和处置人，时限须为 1–720 小时的整数，部门最多 50 字，备注最多 200 字。' };
      }
    } else {
      return { error: '此版本不支持该操作，请前往相应业务页面办理。' };
    }
    return { payload: payload, summary: a.summary, building_name: a.building_name,
      hazard_code: a.hazard_code, assignee_name: a.assignee_name, failure: '' };
  }

  // 不能仅凭成功文案销毁确认卡：回执必须对应本次确认的任务和处理对象。
  function matchesReceipt(data, payload) {
    var h = data && data.hazard;
    if (!h || !positiveInt(h.id) || data.type !== payload.type) { return false; }
    if (payload.type === 'create_report') {
      return h.reporter_id === payload.user_id && h.building_id === payload.building_id &&
        ['pending', 'dispatched', 'merged'].includes(h.status);
    }
    return h.id === payload.hazard_id && h.assignee_id === payload.assignee_id &&
      h.status === 'dispatched' && h.deadline_hours === payload.deadline_hours;
  }

  function confirmCardHtml(card) {
    var a = card.payload;
    var rows = '';
    if (a.type === 'create_report') {
      rows =
        '<div class="assistant-confirm-row"><span>类型</span><b>创建上报</b></div>' +
        '<div class="assistant-confirm-row"><span>楼栋</span><b>' +
          esc(card.building_name || ('#' + a.building_id)) + '</b></div>' +
        '<div class="assistant-confirm-row"><span>描述</span><b>' + esc(a.description) + '</b></div>' +
        '<div class="assistant-confirm-row"><span>位置补充</span><b>' + esc(a.location_detail || '无') + '</b></div>' +
        '<div class="assistant-confirm-note">助手创建上报暂不支持配图，如需配图请前往上报页手动上报。</div>';
    } else {
      rows =
        '<div class="assistant-confirm-row"><span>类型</span><b>派单 / 改派</b></div>' +
        '<div class="assistant-confirm-row"><span>事件</span><b>' + esc(card.hazard_code || ('#' + a.hazard_id)) + '</b></div>' +
        '<div class="assistant-confirm-row"><span>处置人</span><b>' + esc(card.assignee_name || ('#' + a.assignee_id)) + '</b></div>' +
        '<div class="assistant-confirm-row"><span>责任部门</span><b>' + esc(a.department || '处置人所属部门') + '</b></div>' +
        '<div class="assistant-confirm-row"><span>时限</span><b>' +
          esc(a.deadline_hours) + ' 小时</b></div>' +
        '<div class="assistant-confirm-row"><span>备注</span><b>' + esc(a.remark || '无') + '</b></div>';
    }
    var disabled = state.busy ? ' disabled' : '';
    return '<div class="assistant-confirm">' +
      '<div class="assistant-confirm-head"><b>待确认操作</b>' +
        '<span class="assistant-confirm-tag">' +
        (a.type === 'create_report' ? '创建上报' : '派单/改派') + '</span></div>' +
      '<div class="assistant-confirm-summary">' + esc(card.summary || '') + '</div>' +
      rows +
      (card.failure ? '<div class="assistant-bubble error" role="alert">' + esc(card.failure) + '</div>' : '') +
      '<div class="assistant-confirm-actions">' +
        '<button type="button" class="btn assistant-btn-cancel" onclick="CH.assistant.cancel()"' +
          disabled + '>取消</button>' +
        '<button type="button" class="btn primary assistant-btn-ok" onclick="CH.assistant.confirm()"' +
          disabled + '>' + (state.busy ? '执行中…' : (card.failure ? '确认重试' : '确认执行')) + '</button>' +
      '</div>' +
    '</div>';
  }

  function render() {
    if (!els.messages) { return; }
    var html = '';
    state.messages.forEach(function (m) {
      var isUser = m.role === 'user';
      var cls = isUser ? 'assistant-msg assistant-msg-user' : 'assistant-msg assistant-msg-ai';
      var badge = '';
      if (!isUser && !m.welcome && !m.error && m.degraded !== undefined) {
        var deg = !!m.degraded;
        badge = '<span class="assistant-badge ' + (deg ? 'degraded' : 'ai') + '">' +
          (deg ? '规则兜底' : 'AI') + '</span>';
      }
      var bubbleCls = 'assistant-bubble' + (isUser ? ' user' : '') + (m.error ? ' error' : '');
      html += '<div class="' + cls + '"><div class="assistant-msg-inner">' + badge +
        '<div class="' + bubbleCls + '">' + esc(m.text).replace(/\n/g, '<br/>') + '</div></div></div>';
    });
    if (state.retryText) {
      html += '<button type="button" class="btn assistant-retry" onclick="CH.assistant.retry()">重试上一条消息</button>';
    }
    if (state.pending) { html += confirmCardHtml(state.pending); }
    if (state.sending) {
      html += '<div class="assistant-msg assistant-msg-ai"><div class="assistant-msg-inner">' +
        '<div class="assistant-bubble">正在思考…</div></div></div>';
    }
    els.messages.innerHTML = html;
    var locked = state.sending || !!state.pending;
    els.send.disabled = locked;
    els.send.textContent = state.sending ? '…' : '发送';
    els.input.placeholder = state.pending ? '请先确认或取消上方操作' : PLACEHOLDER;
    els.panel.querySelectorAll('.assistant-chip').forEach(function (chip) { chip.disabled = locked; });
  }

  function send(raw, keepDraft) {
    var session = state.session;
    if (!active(session) || state.sending || state.pending) { return; }
    var text = String(raw == null ? '' : raw).trim();
    if (!text) { return; }
    els.input.setCustomValidity('');
    if (Array.from(text).length > 500) {
      els.input.setCustomValidity('单条消息不能超过 500 字，请精简后发送。');
      els.input.reportValidity();
      return;
    }
    var prior = state.history.slice(-10);
    state.messages.push({ role: 'user', text: text, degraded: false, error: false });
    state.sending = true;
    state.retryText = '';
    if (!keepDraft || els.input.value.trim() === text) { els.input.value = ''; }
    render();
    scrollBottom();

    CH.api.assistantChat({ user_id: session.userId, message: text, history: prior })
      .then(function (data) {
        if (!active(session)) { return; }
        state.sending = false;
        var reply = (data && data.reply) ? String(data.reply) : '（助手未返回内容）';
        state.messages.push({
          role: 'assistant', text: reply, degraded: !!(data && data.degraded), error: false
        });
        pushHistory('user', text);
        pushHistory('assistant', reply);
        if (data && data.action) {
          var card = prepareAction(data.action, session.userId);
          if (card.error) {
            state.messages.push({ role: 'assistant', text: '未执行：' + card.error, error: true });
          } else {
            state.pending = card;
          }
        }
        render();
        scrollBottom();
      })
      .catch(function (err) {
        if (!active(session)) { return; }
        state.sending = false;
        state.retryText = text;
        if (!els.input.value) { els.input.value = text; }
        state.messages.push({
          role: 'assistant',
          text: '请求失败：' + ((err && err.message) || '网络异常') + '（可重试）',
          degraded: true, error: true
        });
        render();
        scrollBottom();
      });
  }

  async function confirm() {
    var session = state.session, card = state.pending;
    if (!active(session) || !card || state.busy) { return; }
    state.busy = true;
    render();
    var data;
    try {
      data = await CH.api.assistantExecute(card.payload);
      if (!matchesReceipt(data, card.payload)) {
        throw new Error('执行回执缺失或与确认内容不符');
      }
    } catch (err) {
      if (!active(session)) { return; }
      state.busy = false;
      var rejected = err && err.status >= 400 && err.status < 500;
      card.failure = (rejected ? '操作失败：' : '未能确认执行结果：') + ((err && err.message) || '请求失败') +
        (rejected ? '。可重试，或取消后重新描述。' : '。请核对业务记录，重试将沿用本次请求编号。');
      render();
      scrollBottom();
      return;
    }
    if (!active(session)) { return; }
    state.busy = false;
    state.pending = null;
    var msg = String(data.message || '操作已完成。');
    state.messages.push({ role: 'assistant', text: msg });
    pushHistory('assistant', msg);
    render();
    scrollBottom();

    // 写入已成功；刷新失败不能复活确认卡或诱导用户再次提交。
    var app = window.CHAPP;
    if (!app || !app.refreshAfterAssistant) { return; }
    try {
      await app.refreshAfterAssistant(data.hazard.id);
    } catch (err) {
      if (active(session) && app.toast) { app.toast('操作已完成，请手动刷新页面查看最新数据'); }
    }
  }

  function cancel() {
    if (!active(state.session) || !state.pending || state.busy) { return; }
    var msg = state.pending.failure ? '已关闭确认卡，不再重试。请在业务页面核对执行结果。' :
      '已取消该操作，未修改任何数据。';
    state.pending = null;
    state.messages.push({ role: 'assistant', text: msg });
    pushHistory('assistant', msg);
    render();
    scrollBottom();
  }

  state.messages = [welcomeMessage()];

  CH.assistant = {
    mount: mount,
    reset: reset,
    open: open,
    close: close,
    toggle: toggle,
    send: send,
    retry: function () { send(state.retryText, true); },
    confirm: confirm,
    cancel: cancel,
    isOpen: function () { return state.open; },
    isMounted: function () { return state.mounted; }
  };
})();
