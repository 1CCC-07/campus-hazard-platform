/* 传感器阈值：只信任当前会话的授权接口，不从点位管理权限推断。 */
(function () {
  'use strict';
  const CH = window.CH;
  const app = () => window.CHAPP;
  const esc = value => app().esc(value);
  const byId = id => document.getElementById(id);
  const delegationPath = '/sensors/threshold-access/delegations';
  const statusLabels = {
    pending: '待审批', approved: '已生效', rejected: '已拒绝',
    withdrawn: '已撤回', revoked: '已撤销', invalidated: '已失效'
  };
  let access = null;

  // 每轮加载使用独立对象。刷新、切页、离开会话均使之前的读写回调失效。
  function current(snapshot) {
    return !!snapshot && snapshot === access && snapshot.user === CH.state.user;
  }
  function canEdit() { return current(access) && access.edit; }
  function canCreateDelete() { return current(access) && access.createDelete; }
  function canGrant() { return current(access) && access.grant && CH.perm.current().is_super; }

  function reset() {
    if (access) { access.controller.abort(); }
    access = null;
    if (byId('sensor-access-dialog')) { app().closeModal(); }
  }

  async function load() {
    reset();
    if (!CH.state.user) { return; }
    const snapshot = access = {
      user: CH.state.user, controller: new AbortController(), cards: new Map(),
      edit: false, grant: false, createDelete: false, request: false, review: false,
      accounts: [], targets: [], records: [], note: '正在查询阈值权限…'
    };
    // 授权服务不可用时，列表仍应在有限时间内出现。
    const timer = setTimeout(() => snapshot.controller.abort(), 4000);
    try {
      const data = await CH.api.sensorThresholdAccess(snapshot.controller.signal);
      if (!current(snapshot)) { return; }
      if (!data || typeof data.can_edit !== 'boolean' || typeof data.can_grant !== 'boolean' || !Array.isArray(data.accounts)) {
        throw new Error('阈值授权数据异常');
      }
      const p = CH.perm.current();
      const grant = data.can_grant && p.is_super;
      const supervisor = p.is_supervisor && !p.is_super && !p.is_admin;
      const request = supervisor && data.can_edit && data.can_request_delegation === true;
      const review = p.is_super && data.can_review_delegation === true;
      const uid = Number(snapshot.user.id);
      const validId = id => Number.isSafeInteger(id) && id > 0;
      if (grant) {
        snapshot.accounts = data.accounts.filter(a => a && validId(a.id) && typeof a.granted === 'boolean');
      }
      if (request && Array.isArray(data.delegation_targets)) {
        snapshot.targets = data.delegation_targets.filter(a => a && validId(a.id) && a.manager_id === uid && a.id !== uid);
      }
      if ((review || supervisor) && Array.isArray(data.delegations)) {
        snapshot.records = data.delegations.filter(r => r && validId(r.id) && (review || r.applicant_id === uid));
      }
      snapshot.createDelete = data.can_create_delete === true;
      snapshot.request = request;
      snapshot.review = review;
      snapshot.grant = grant;
      snapshot.edit = data.can_edit;
      snapshot.note = data.can_edit ? '已获授权，可设置阈值' : '阈值只读，请联系超级管理员授权';
    } catch (e) {
      if (!current(snapshot)) { return; }
      snapshot.note = [404, 405, 422].includes(e.status)
        ? '当前服务未升级，阈值设置请使用本机新版服务'
        : e.status === 403 ? '当前账号无阈值访问权限' : '阈值权限读取失败，请刷新重试';
    } finally {
      clearTimeout(timer);
    }
  }

  function header() {
    if (!current(access)) { return ''; }
    let result = canGrant()
      ? '<button type="button" class="btn ghost" id="sensor-grants" aria-haspopup="dialog">阈值授权</button>'
      : `<span class="sa-note${canEdit() ? ' sa-authorized' : ''}">${esc(access.note)}</span>`;
    if (access.review || access.request || access.records.length) {
      const pending = access.records.filter(r => r.status === 'pending').length;
      const label = access.review ? '转授审批' : access.request ? '申请转授' : '转授记录';
      result += `<button type="button" class="btn ghost" id="sensor-delegations" aria-haspopup="dialog">${label}${pending ? `<span>${pending} 待审</span>` : ''}</button>`;
    }
    return result;
  }

  function action(sensor) {
    if (!canEdit() || !Number.isSafeInteger(sensor.id) || sensor.id < 1) { return ''; }
    access.cards.set(sensor.id, sensor);
    return `<button type="button" class="btn small ghost" data-sen-action="threshold" data-threshold-id="${sensor.id}" aria-haspopup="dialog">阈值设置</button>`;
  }

  function open(title, body, footer, trigger) {
    app().openModal(title, `${body}<div class="sen-inline-error" role="alert" hidden></div>`, footer);
    const dialog = document.querySelector('#modal-root .modal');
    dialog.id = 'sensor-access-dialog';
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-label', title);
    function close() {
      if (dialog.ariaBusy === 'true') { return; }
      app().closeModal();
      trigger.focus();
    }
    dialog.parentElement.onclick = e => { if (e.target === dialog.parentElement) { close(); } };
    dialog.querySelector('[data-sa-close]').onclick = close;
    dialog.onkeydown = e => {
      if (e.key === 'Escape') { close(); }
      if (e.key !== 'Tab') { return; }
      const focusable = Array.from(dialog.querySelectorAll('input,button')).filter(el => !el.disabled && el.offsetWidth);
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (first && e.target === (e.shiftKey ? first : last)) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
      }
    };
    return dialog;
  }

  function showError(dialog, text) {
    const error = dialog.querySelector('[role="alert"]');
    error.textContent = text;
    error.hidden = !text;
  }

  async function save(dialog, request, message) {
    const snapshot = access;
    if (!current(snapshot) || !dialog.isConnected || dialog.ariaBusy === 'true') { return; }
    const controls = dialog.querySelectorAll('button:enabled,input:enabled');
    showError(dialog, '');
    dialog.ariaBusy = 'true';
    controls.forEach(el => { el.disabled = true; });
    try {
      await request();
    } catch (e) {
      if (!current(snapshot) || !dialog.isConnected) { return; }
      if (e.status === 403 || e.code === 40300) {
        message = '阈值权限已变更，当前账号无权操作';
      } else if ([40027, 40028, 40029, 40030].includes(e.code)) {
        message = e.message || '授权或申请状态已变更，请重新确认';
      } else if (e.status === 404 || e.status === 405) {
        message = '账号、点位或服务已变更，请重新确认';
      } else {
        dialog.ariaBusy = 'false';
        controls.forEach(el => { el.disabled = false; });
        showError(dialog, e.message || '保存失败，请重试');
        return;
      }
    }
    if (!current(snapshot) || !dialog.isConnected) { return; }
    reset();
    app().toast(message);
    await CH.sensors.refresh();
  }

  function openGrants(trigger) {
    if (!canGrant()) { return; }
    const accounts = access.accounts;
    const dialog = open('阈值授权', `
      <p class="muted">仅可授权给启用的管理员和部门主管。授权后可设置所有传感器的阈值。${access.review ? '收回主管权限会使其转授一并失效。' : ''}</p>
      <input class="input" type="search" placeholder="搜索姓名、账号或部门" aria-label="搜索授权账号" autocomplete="off">
      <div class="sa-summary"><b>可授权账号 · ${accounts.length}</b><span>已授权 ${accounts.filter(a => a.granted).length} 人</span></div>
      <ul class="sa-accounts"></ul>`, '<button class="btn" data-sa-close>关闭</button>', trigger);
    dialog.classList.add('sa-grants');
    const search = dialog.querySelector('input');
    const list = dialog.querySelector('ul');
    function render() {
      const key = search.value.trim().toLowerCase();
      list.innerHTML = accounts.filter(a => [a.name, a.username, a.dept].join(' ').toLowerCase().includes(key)).map(a => `
        <li>
          <div><b>${esc(a.name)}</b> <span class="muted">${esc(a.username)}</span>
            <small>${esc(a.dept || '未分组')} · ${esc(a.role_label)}</small></div>
          <span class="${a.granted ? 'sa-authorized' : 'muted'}">${a.granted ? '已授权' : '未授权'}</span>
          <button type="button" class="btn small ${a.granted ? 'danger' : 'ghost'}" data-grant-id="${a.id}">${a.granted ? '收回' : '授予'}</button>
        </li>`).join('') || `<li class="muted">${accounts.length ? '未找到符合条件的账号' : '暂无可授权账号'}</li>`;
    }
    search.oninput = render;
    list.onclick = e => {
      if (!canGrant()) { return; }
      const account = accounts.find(a => a.id === Number(e.target.dataset.grantId));
      if (!account) { return; }
      save(dialog, () => CH.api.setSensorThresholdAccess(account.id, !account.granted),
        account.granted ? '已收回阈值设置权限' : '已授予阈值设置权限');
    };
    render();
    search.focus();
  }

  function openDelegations(trigger) {
    if (!current(access) || !(access.review || access.request || access.records.length)) { return; }
    const snapshot = access;
    const { review, request, targets, records, user } = snapshot;
    const title = review ? '转授审批' : request ? '申请转授' : '转授记录';
    const summary = review ? '通过后，员工可查看所有点位和读数、设置阈值。已生效的转授可随时撤销。'
      : '仅限同部门直属员工。须经超级管理员审批后生效；审批前可撤回本人的申请。';
    const dialog = open(title, `
      <p class="muted">${summary}</p>
      <input class="input" type="search" placeholder="搜索姓名、账号或部门" aria-label="搜索转授人员" autocomplete="off">
      <div class="sa-requests"></div>`, '<button class="btn" data-sa-close>关闭</button>', trigger);
    dialog.classList.add('sa-grants', 'sa-delegations');
    const search = dialog.querySelector('input');
    const container = dialog.querySelector('.sa-requests');
    const actions = new Map();
    function button(action, id, label, send, success, tone = 'ghost') {
      const key = `${action}-${id}`;
      actions.set(key, () => save(dialog, send, success));
      return `<button class="btn small ${tone}" type="button" data-sa-action="${key}" data-${action}-id="${id}">${label}</button>`;
    }
    function targetRow(a) {
      const control = a.delegation_status === 'none'
        ? button('request', a.id, '申请', () => CH.api.post(delegationPath, { target_user_id: a.id }), '已提交申请，等待超级管理员审批')
        : `<span class="muted">${a.delegation_status === 'granted' ? '已生效' : '待审批'}</span>`;
      return `<li><div><b>${esc(a.name)}</b> <small>${esc(a.username)}</small>
        <small class="sa-detail">${esc(a.dept)} · ${esc(a.role_label)}</small></div>${control}</li>`;
    }
    function recordRow(r) {
      const path = `${delegationPath}/${r.id}`;
      const own = r.applicant_id === Number(user.id);
      let buttons = '';
      if (r.status === 'pending' && own) {
        buttons = button('withdraw', r.id, '撤回', () => CH.api.post(path + '/withdraw'), '已撤回转授申请');
      } else if (r.status === 'pending' && review) {
        buttons = button('approve', r.id, '通过', () => CH.api.post(path + '/decide', { approve: true }), '已通过申请，转授生效') +
          button('reject', r.id, '拒绝', () => CH.api.post(path + '/decide', { approve: false }), '已拒绝转授申请', 'danger');
      } else if (r.status === 'approved' && review) {
        buttons = button('revoke', r.id, '撤销', () => CH.api.post(path + '/revoke'), '已撤销员工的阈值权限', 'danger');
      }
      const label = Object.hasOwn(statusLabels, r.status) ? statusLabels[r.status] : '状态未知';
      return `<li><div><b>${esc(r.target_name)}</b> <small>${esc(r.target_username)}</small>
        <span class="sa-record-status" data-state="${esc(r.status)}">${label}</span>
        <small class="sa-detail">${esc(r.dept)} · ${review ? `申请人 ${esc(r.applicant_name)}（${esc(r.applicant_username)}） · ` : ''}${esc(CH.dict.fmtTime(r.created_at))}</small>
        ${r.note ? `<small class="sa-detail">审批备注：${esc(r.note)}</small>` : ''}</div>
        <div class="sa-row-actions">${buttons}</div></li>`;
    }
    function section(label, rows, renderer) {
      return rows.length ? `<section><h4>${label} · ${rows.length}</h4><ul>${rows.map(renderer).join('')}</ul></section>` : '';
    }
    function render() {
      actions.clear();
      const term = search.value.trim().toLowerCase();
      const matches = (...values) => values.join(' ').toLowerCase().includes(term);
      const people = targets.filter(a => matches(a.name, a.username, a.dept));
      const visible = records.filter(r => matches(r.target_name, r.target_username, r.applicant_name, r.applicant_username, r.dept));
      const candidates = request && !term && !targets.length ? '<p class="muted">暂无符合条件的直属员工</p>' : section('直属员工', people, targetRow);
      container.innerHTML = section('待审批', visible.filter(r => r.status === 'pending'), recordRow) + candidates +
        section('已生效', visible.filter(r => r.status === 'approved'), recordRow) +
        section('历史记录', visible.filter(r => !['pending', 'approved'].includes(r.status)), recordRow) ||
        `<p class="muted">${term ? '未找到符合条件的记录' : '暂无转授申请'}</p>`;
    }
    container.onclick = event => {
      if (current(snapshot)) { actions.get(event.target.dataset.saAction)?.(); }
    };
    search.oninput = render;
    render();
    search.focus();
  }

  function openThreshold(trigger) {
    if (!canEdit()) { return; }
    const s = access.cards.get(Number(trigger.dataset.thresholdId));
    if (!s) { return; }
    const unit = s.unit ? ' ' + s.unit : '';
    const display = n => n == null ? '未设置' : n + unit;
    const dialog = open('阈值设置', `
      <div class="sa-point"><b>${esc(s.name)}</b> <small>${esc(s.code)}</small>
        <p>当前读数 ${s.value == null ? '—' : esc(display(s.value))} · 原阈值 ${esc(display(s.threshold))}</p></div>
      <form id="sa-form" novalidate autocomplete="off">
        <label for="sensor-threshold">告警阈值${esc(unit)}</label>
        <input class="input" id="sensor-threshold" type="number" min="0" step="any" required inputmode="decimal"
          aria-describedby="sa-preview" placeholder="请输入非负数" value="${esc(s.threshold)}">
        <div id="sa-preview" aria-live="polite"></div>
        <small>保存后按新阈值判断当前读数，不改写历史读数。</small>
      </form>
      <div id="sa-clear-prompt" hidden>确认清除该点位的阈值？清除后不再按阈值预警或告警，历史读数保留。</div>`, `
      <div class="sa-buttons" id="sa-edit-actions">
        ${s.threshold == null ? '' : '<button class="btn danger" id="threshold-clear">清除阈值</button>'}
        <button class="btn" data-sa-close>取消</button>
        <button class="btn primary" id="threshold-save" form="sa-form" type="submit">保存阈值</button>
      </div>
      <div class="sa-buttons" id="sa-clear-actions" hidden>
        <button class="btn" id="threshold-cancel-clear">取消</button>
        <button class="btn danger" id="threshold-confirm">确认清除</button>
      </div>`, trigger);
    const input = byId('sensor-threshold');
    const form = byId('sa-form');
    function preview() {
      showError(dialog, '');
      const n = input.valueAsNumber;
      const output = byId('sa-preview');
      if (!Number.isFinite(n) || n < 0) {
        output.textContent = '示例：阈值为 25 时，读数达到 20（80%）开始预警，超过 25 才告警。';
      } else if (n === 0) {
        output.textContent = '阈值为 0 时无预警区间，读数大于 0 即告警。';
      } else {
        const warning = Number((n * 0.8).toPrecision(14));
        output.innerHTML = `<div><b>预警</b>达到 ${esc(display(warning))}（80%）至等于阈值</div>
          <div><b>告警</b>超过 ${esc(display(n))}</div>`;
      }
    }
    function update(threshold) {
      if (canEdit()) {
        save(dialog, () => CH.api.updateSensor(s.id, { threshold }), threshold === null ? '已清除阈值' : '已保存阈值');
      }
    }
    form.onsubmit = event => {
      event.preventDefault();
      if (form.hidden) { return; }
      if (!input.validity.valid || !Number.isFinite(input.valueAsNumber) || input.valueAsNumber < 0) {
        showError(dialog, '请输入大于或等于 0 的有效数字。');
        input.focus();
        return;
      }
      update(input.valueAsNumber);
    };
    function confirmClear(show) {
      showError(dialog, '');
      form.hidden = byId('sa-edit-actions').hidden = show;
      byId('sa-clear-prompt').hidden = byId('sa-clear-actions').hidden = !show;
      (show ? byId('threshold-cancel-clear') : input).focus();
    }
    if (s.threshold != null) {
      byId('threshold-clear').onclick = () => confirmClear(true);
      byId('threshold-cancel-clear').onclick = () => confirmClear(false);
      byId('threshold-confirm').onclick = () => update(null);
    }
    input.oninput = preview;
    preview();
    input.focus();
    input.select();
  }

  document.addEventListener('click', event => {
    const button = event.target.closest('#sen-view button');
    if (!button || button.disabled) { return; }
    if (button.id === 'sensor-grants') { openGrants(button); }
    if (button.id === 'sensor-delegations') { openDelegations(button); }
    if (button.dataset.thresholdId) { openThreshold(button); }
  });
  CH.sensorAccess = { load, header, action, canEdit, canCreateDelete, reset };
})();
