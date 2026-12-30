/* 看板、事件列表、校园地图、处置人员、复核与督办。详情复用 CHAPP.openDetail。 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  var D = CH.dict;
  var API = CH.api;
  // admin.js 所在目录：用于同源静态资源相对路径（浏览器同源托管与 Tauri 内置前端资源均适用）。
  var SCRIPT_BASE = (function () {
    var s = document.currentScript;
    var href = (s && s.src) || '';
    if (!href) { return ''; }
    try { return new URL('.', href).href; } catch (e) { return ''; }
  })();

  var state = {
    activeTab: 'overview',
    overview: null,
    overviewStatus: 'idle',
    overviewError: '',
    hazards: [],
    hazardsStatus: 'idle',
    hazardsError: '',
    filters: { status: '', severity: '', category: '', q: '', overdue: false },
    page: 1,
    pageSize: 10,
    selectedBuilding: null,
    mapZoom: 1,
    reviewFilter: 'pending',
    reviews: [],
    reviewsStatus: 'idle',
    reviewsError: '',
    // 督办 / 问责
    users: [],
    supStatus: 'idle',
    supError: '',
    supOverdue: null,
    supRecords: [],
    supFilter: '',
    // 账号 / 复核员设置
    accounts: [],
    accountsStatus: 'idle',
    accountsError: ''
  };

  // ---------------- 共享工具 ----------------
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  function q(sel) { return document.querySelector(sel); }
  function toast(msg) {
    if (window.CHAPP && window.CHAPP.toast) { window.CHAPP.toast(msg); return; }
    var el = document.getElementById('toast');
    if (!el) { return; }
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { el.classList.add('hidden'); }, 2200);
  }
  function goTab(tab) { if (window.CHAPP && window.CHAPP.go) { window.CHAPP.go(tab); } }
  function openDetail(id) { if (window.CHAPP && window.CHAPP.openDetail) { window.CHAPP.openDetail(id); } }

  function loadingHtml(text) {
    return '<div class="adm-state"><div class="adm-loading-dots"><i></i><i></i><i></i></div>' +
      '<div class="adm-state-title">' + esc(text || '加载中…') + '</div></div>';
  }
  function emptyHtml(icon, title, sub) {
    return '<div class="adm-state"><div class="adm-state-icon">' + (icon || '📭') + '</div>' +
      '<div class="adm-state-title">' + esc(title || '暂无数据') + '</div>' +
      (sub ? '<div class="adm-state-sub">' + esc(sub) + '</div>' : '') + '</div>';
  }
  function errorHtml(message, retryExpr) {
    return '<div class="adm-state"><div class="adm-state-icon">⚠️</div>' +
      '<div class="adm-state-title">加载失败</div>' +
      '<div class="adm-state-sub">' + esc(message || '请稍后重试') + '</div>' +
      '<button class="btn primary" onclick="' + retryExpr + '">重新加载</button></div>';
  }

  function isOverdue(h) {
    return (h.status === 'pending' || h.status === 'dispatched' || h.status === 'processing' || h.status === 'reviewing') &&
      h.deadline_at && new Date(h.deadline_at).getTime() < Date.now();
  }
  function initial(name) { return name ? String(name).trim().slice(0, 1) : '?'; }

  function sevBadge(s) {
    var c = D.sevColor(s);
    return '<span class="badge" style="color:' + c + '">' + esc(D.severityLabel(s)) + '</span>';
  }
  function statusBadge(st) {
    var c = D.statusColor(st);
    return '<span class="badge" style="color:' + c + '">' + esc(D.statusLabel(st)) + '</span>';
  }
  function prioBadge(p) {
    var k = p || 'normal';
    return '<span class="badge" style="color:' + D.priorityColor(k) + '">优先级 ' + esc(D.priorityLabel(k)) + '</span>';
  }

  // ---------------- 总览看板 ----------------
  var KPI_ICONS = {
    total: '<svg viewBox="0 0 24 24"><path d="M12 2 3 7v10l9 5 9-5V7l-9-5zm0 2.3L18.6 8 12 11.7 5.4 8 12 4.3zM5 9.9l6 3.3v6.3l-6-3.3V9.9zm8 9.6v-6.3l6-3.3v6.3l-6 3.3z"/></svg>',
    active: '<svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm1 10.6 4.2 2.5-.8 1.4L11 13V6h2z"/></svg>',
    reviewing: '<svg viewBox="0 0 24 24"><path d="M19 3h-4.2a3 3 0 0 0-5.6 0H5a2 2 0 0 0-2 2v15a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2zm-7 1a1 1 0 1 1-1 1 1 1 0 0 1 1-1zm-1.2 13.6-3.5-3.5 1.4-1.4 2.1 2.1 4.6-4.6 1.4 1.4z"/></svg>',
    overdue: '<svg viewBox="0 0 24 24"><path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/></svg>',
    close: '<svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm-1.2 14.6-3.5-3.5 1.4-1.4 2.1 2.1 4.6-4.6 1.4 1.4z"/></svg>',
    rate: '<svg viewBox="0 0 24 24"><path d="M3 17.2 9 11l4 4 7.3-7.3-1.4-1.4L13 12.2l-4-4-7.4 7.4zM21 6h-2v3h-3v2h3v3h2v-3h3V9h-3z"/></svg>'
  };

  function renderOverviewView() {
    var v = q('#view');
    if (!v) { return; }
    state.activeTab = 'overview';
    state.overviewStatus = 'loading';
    v.innerHTML = '<div class="adm-view">' + loadingHtml('加载总览数据…') + '</div>';
    API.overview().then(function (data) {
      if (!v.isConnected || state.activeTab !== 'overview') { return; }
      if (!data || !data.kpi) {
        state.overviewStatus = 'empty';
        state.overview = null;
        paintOverview();
        return;
      }
      state.overview = data;
      state.overviewStatus = 'ready';
      state.overviewError = '';
      paintOverview();
    }).catch(function (e) {
      if (!v.isConnected || state.activeTab !== 'overview') { return; }
      state.overviewStatus = 'error';
      state.overviewError = (e && e.message) || '请求失败';
      v.innerHTML = '<div class="adm-view">' + errorHtml(state.overviewError, 'CH.admin.refreshOverview()') + '</div>';
    });
  }

  function refreshOverview() { renderOverviewView(); }

  function paintOverview() {
    var v = q('#view');
    if (!v) { return; }
    if (state.overviewStatus === 'empty' || !state.overview) {
      v.innerHTML = '<div class="adm-view">' + emptyHtml('📊', '暂无总览数据', '后端尚未返回看板统计数据') + '</div>';
      return;
    }
    var d = state.overview;
    var k = d.kpi || {};
    var buildings = d.buildings || [];
    var html = '<div class="adm-view">';
    if ((k.total || 0) === 0) {
      html += '<div class="banner info" style="margin-bottom:12px">当前暂无隐患事件，以下指标为初始状态。</div>';
    }
    html += renderKpi(k, d, buildings);
    html += '<div class="adm-grid-2">' + trendCard() + statusCard(d.by_status || {}) + '</div>';
    html += '<div class="adm-grid-3">' + categoryCard(d.by_category || {}) +
      severityDeptCard(d.by_severity || {}, k.total || 0, d.dept_load || []) +
      recentCard(d.recent || []) + '</div>';
    html += '</div>';
    v.innerHTML = html;
    drawTrend(d.trend || []);
  }

  function renderKpi(k, d, buildings) {
    var bs = d.by_status || {};
    var highOpen = 0;
    buildings.forEach(function (b) { highOpen += (b.high || 0); });
    var cards = [
      { key: 'total', label: '累计隐患事件', value: k.total || 0, unit: '件', sub: '累计上报 <b>' + (k.report_count || 0) + '</b> 人次 · 合并 <b>' + (k.merged || 0) + '</b> 条', color: 'var(--primary)', soft: '#EAF3FF' },
      { key: 'active', label: '处置中事件', value: k.active || 0, unit: '件', sub: '已派单/处理中 <b>' + ((bs.dispatched || 0) + (bs.processing || 0)) + '</b> · 待派单 <b>' + (k.pending || 0) + '</b>', color: 'var(--warn)', soft: '#FEF3DF' },
      { key: 'reviewing', label: '待验收', value: k.reviewing || 0, unit: '件', sub: '高危未闭环 <b>' + highOpen + '</b> 件，请优先关注', color: '#7A5AF8', soft: '#EFEBFF' },
      { key: 'overdue', label: '已超时', value: k.overdue || 0, unit: '件', sub: (k.overdue ? '存在超过处置时限的事件' : '当前无超时事件'), color: 'var(--high)', soft: '#FDECEC' },
      { key: 'close', label: '平均闭环时长', value: k.avg_close_hours || 0, unit: 'h', sub: '按已归档事件统计', color: 'var(--ok)', soft: '#E6F5EC' },
      { key: 'rate', label: '按期归档率', value: k.on_time_rate || 0, unit: '%', sub: '已归档 <b>' + (k.closed || 0) + '</b> 件', color: '#0BA5EC', soft: '#E0F5FE' }
    ];
    return '<div class="adm-kpi-grid">' + cards.map(function (c) {
      return '<div class="adm-kpi" style="--kpi-color:' + c.color + ';--kpi-soft:' + c.soft + '">' +
        '<div class="adm-kpi-top"><span class="adm-kpi-icon">' + (KPI_ICONS[c.key] || '') + '</span>' + esc(c.label) + '</div>' +
        '<div class="adm-kpi-value">' + esc(c.value) + '<small>' + esc(c.unit) + '</small></div>' +
        '<div class="adm-kpi-sub">' + c.sub + '</div></div>';
    }).join('') + '</div>';
  }

  function trendCard() {
    return '<div class="adm-card">' +
      '<div class="adm-card-head"><h3>近 7 日趋势</h3>' +
      '<div class="adm-legend"><span><i class="adm-dot" style="background:var(--primary)"></i>新增上报</span>' +
      '<span><i class="adm-dot" style="background:var(--ok)"></i>验收归档</span></div></div>' +
      '<div id="admTrendChart" class="adm-chart-box"></div></div>';
  }

  function drawTrend(trend) {
    var box = q('#admTrendChart');
    if (!box) { return; }
    if (!trend || !trend.length) {
      box.innerHTML = '<div class="empty">暂无趋势数据</div>';
      return;
    }
    var w = Math.max(box.clientWidth || 560, 300);
    var h = 210;
    var padL = 32, padR = 12, padT = 14, padB = 26;
    var maxV = 4;
    trend.forEach(function (t) {
      maxV = Math.max(maxV, t.created || 0, t.closed || 0);
    });
    var yMax = Math.ceil(maxV / 2) * 2;
    var n = trend.length;
    function x(i) { return padL + (i * (w - padL - padR)) / Math.max(1, n - 1); }
    function y(v) { return padT + (1 - (v || 0) / yMax) * (h - padT - padB); }

    var grid = '';
    for (var g = 0; g <= 4; g++) {
      var val = (yMax / 4) * g;
      var gy = y(val);
      grid += '<line x1="' + padL + '" y1="' + gy + '" x2="' + (w - padR) + '" y2="' + gy + '" stroke="#EEF1F5" stroke-width="1"/>' +
        '<text x="' + (padL - 8) + '" y="' + (gy + 4) + '" text-anchor="end" font-size="11" fill="#98A2B3">' + val + '</text>';
    }
    function line(key) {
      return trend.map(function (t, i) {
        return (i === 0 ? 'M' : 'L') + x(i).toFixed(1) + ',' + y(t[key]).toFixed(1);
      }).join(' ');
    }
    function area(key) {
      return line(key) + ' L' + x(n - 1).toFixed(1) + ',' + (h - padB) + ' L' + x(0).toFixed(1) + ',' + (h - padB) + ' Z';
    }
    function dots(key, color) {
      return trend.map(function (t, i) {
        return '<circle cx="' + x(i).toFixed(1) + '" cy="' + y(t[key]).toFixed(1) + '" r="4" fill="#fff" stroke="' + color +
          '" stroke-width="2.4" data-i="' + i + '" class="adm-trend-dot"/>';
      }).join('');
    }
    var xLabels = trend.map(function (t, i) {
      var ds = String(t.date || '');
      return '<text x="' + x(i).toFixed(1) + '" y="' + (h - 8) + '" text-anchor="middle" font-size="11" fill="#86909C">' + esc(ds.slice(5)) + '</text>';
    }).join('');
    box.innerHTML = '<svg viewBox="0 0 ' + w + ' ' + h + '" width="100%" height="' + h + '">' +
      '<defs>' +
      '<linearGradient id="admGradBlue" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--primary)" stop-opacity=".22"/><stop offset="1" stop-color="var(--primary)" stop-opacity="0"/></linearGradient>' +
      '<linearGradient id="admGradGreen" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--ok)" stop-opacity=".16"/><stop offset="1" stop-color="var(--ok)" stop-opacity="0"/></linearGradient>' +
      '</defs>' + grid +
      '<path d="' + area('created') + '" fill="url(#admGradBlue)"/>' +
      '<path d="' + area('closed') + '" fill="url(#admGradGreen)"/>' +
      '<path d="' + line('created') + '" fill="none" stroke="var(--primary)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>' +
      '<path d="' + line('closed') + '" fill="none" stroke="var(--ok)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>' +
      dots('created', 'var(--primary)') + dots('closed', 'var(--ok)') + xLabels + '</svg>' +
      '<div class="adm-chart-tip hidden" id="admTrendTip"></div>';
    var tip = box.querySelector('#admTrendTip');
    Array.prototype.forEach.call(box.querySelectorAll('.adm-trend-dot'), function (dot) {
      dot.addEventListener('mouseenter', function () {
        var i = Number(dot.getAttribute('data-i'));
        var t = trend[i] || {};
        var ds = String(t.date || '');
        tip.innerHTML = '<b>' + esc(ds.slice(5)) + '</b>　新增 ' + (t.created || 0) + ' · 归档 ' + (t.closed || 0);
        tip.style.left = (Number(dot.getAttribute('cx')) / w) * 100 + '%';
        tip.style.top = (Number(dot.getAttribute('cy')) / h) * 100 + '%';
        tip.classList.remove('hidden');
      });
      dot.addEventListener('mouseleave', function () { tip.classList.add('hidden'); });
    });
  }

  function statusCard(bs) {
    var order = ['dispatched', 'processing', 'pending', 'reviewing', 'closed', 'merged', 'returned', 'withdrawn'];
    Object.keys(bs).forEach(function (k) {
      if (order.indexOf(k) < 0) { order.push(k); }
    });
    var total = 0;
    order.forEach(function (k) { total += Number(bs[k]) || 0; });
    var r = 56, c = 2 * Math.PI * r, cx = 75, cy = 75, sw = 20;
    var offset = 0;
    var circles = '';
    order.forEach(function (k) {
      var val = Number(bs[k]) || 0;
      if (!val || !total) { return; }
      var len = (val / total) * c;
      circles += '<circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" stroke="' + D.statusColor(k) +
        '" stroke-width="' + sw + '" stroke-dasharray="' + (len - 3).toFixed(2) + ' ' + (c - len + 3).toFixed(2) +
        '" stroke-dashoffset="' + (-offset).toFixed(2) + '" stroke-linecap="round" transform="rotate(-90 ' + cx + ' ' + cy + ')">' +
        '<title>' + esc(D.statusLabel(k)) + ' ' + val + '</title></circle>';
      offset += len;
    });
    var legend = order.map(function (k) {
      return '<div class="adm-dl-item"><i style="background:' + D.statusColor(k) + '"></i>' + esc(D.statusLabel(k)) +
        '<b>' + (Number(bs[k]) || 0) + '</b></div>';
    }).join('');
    return '<div class="adm-card">' +
      '<div class="adm-card-head"><h3>事件状态分布</h3></div>' +
      '<div class="adm-donut-layout"><div class="adm-donut-box"><svg viewBox="0 0 150 150" width="150" height="150">' +
      '<circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" stroke="#F0F2F5" stroke-width="' + sw + '"/>' + circles +
      '</svg><div class="adm-donut-center"><b>' + total + '</b><span>全部事件</span></div></div>' +
      '<div class="adm-donut-legend">' + legend + '</div></div></div>';
  }

  function categoryCard(byCat) {
    var keys = Object.keys(D.CATEGORIES);
    var max = 1;
    keys.forEach(function (k) { max = Math.max(max, Number(byCat[k]) || 0); });
    var rows = keys.map(function (k) {
      var val = Number(byCat[k]) || 0;
      return '<div class="adm-bar-row"><span class="label">' + esc(D.categoryLabel(k)) + '</span>' +
        '<div class="adm-bar-track"><div class="adm-bar-fill" style="width:' + ((val / max) * 100) + '%;background:' + D.catColor(k) + '"></div></div>' +
        '<span class="num">' + val + '</span></div>';
    }).join('');
    return '<div class="adm-card"><div class="adm-card-head"><h3>隐患类别分布</h3><span class="muted small">按事件数</span></div>' +
      '<div class="adm-bars">' + rows + '</div></div>';
  }

  function severityDeptCard(bySev, total, deptLoad) {
    var defs = ['high', 'medium', 'low'];
    var blocks = defs.map(function (k) {
      var val = Number(bySev[k]) || 0;
      var pct = total ? Math.round((val / total) * 100) : 0;
      return '<div class="adm-sev-block" style="--sc:' + D.sevColor(k) + ';--sbg:' + D.sevSoft(k) + '">' +
        '<div class="n">' + val + '</div><div class="t"><i></i>' + esc(D.severityLabel(k)) + ' · ' + pct + '%</div></div>';
    }).join('');
    var deptHtml;
    if (!deptLoad || !deptLoad.length) {
      deptHtml = '<div class="muted small">暂无数据</div>';
    } else {
      var max = 1;
      deptLoad.forEach(function (x) { max = Math.max(max, x.total || 0); });
      deptHtml = deptLoad.map(function (x) {
        var active = x.active || 0, closed = x.closed || 0;
        return '<div class="adm-dept-row"><span class="dept-name" title="' + esc(x.department) + '">' + esc(x.department) + '</span>' +
          '<div class="dept-track"><div class="dept-active" style="width:' + ((active / max) * 100) + '%"></div>' +
          '<div class="dept-closed" style="width:' + ((closed / max) * 100) + '%"></div></div>' +
          '<span class="dept-num">活跃 ' + active + ' / 共 ' + (x.total || 0) + '</span></div>';
      }).join('');
    }
    return '<div class="adm-card"><div class="adm-card-head"><h3>隐患等级构成</h3><span class="muted small">高危优先处置</span></div>' +
      '<div class="adm-sev-blocks">' + blocks + '</div>' +
      '<div class="adm-divider"></div>' +
      '<div class="adm-card-head"><h3>责任部门负载</h3></div>' +
      '<div class="adm-dept-load">' + deptHtml + '</div></div>';
  }

  function recentCard(recent) {
    var items;
    if (!recent.length) {
      items = '<div class="muted small" style="padding:12px">暂无上报</div>';
    } else {
      items = recent.slice(0, 7).map(function (h) {
        return '<div class="adm-recent-item" onclick="CH.admin.openDetail(' + (h.merged_into_id || h.id) + ')">' +
          '<span class="adm-recent-dot" style="background:' + D.statusColor(h.status) + '"></span>' +
          '<div class="adm-recent-main"><div class="adm-recent-title">' + esc(h.title) + '</div>' +
          '<div class="adm-recent-sub">' + esc(h.building_name || '') + (h.location_detail ? ' · ' + esc(h.location_detail) : '') +
          ' · ' + esc(h.assignee_name || '待派单') + ' · ' + D.fmtTime(h.created_at) + '</div></div>' +
          sevBadge(h.severity) + (h.overdue ? '<span class="badge" style="color:var(--high)">超时</span>' : '') +
          '</div>';
      }).join('');
    }
    return '<div class="adm-card"><div class="adm-card-head"><h3>最新上报</h3>' +
      '<button class="adm-link-btn" onclick="CH.admin.goTab(\'list\')">查看全部 →</button></div>' +
      '<div class="adm-recent-list">' + items + '</div></div>';
  }

  // ---------------- 事件列表 ----------------
  var STATUS_SEGMENTS = [
    ['', '全部'], ['pending', '待派单'], ['dispatched', '已派单'], ['processing', '处理中'],
    ['reviewing', '待验收'], ['closed', '已归档'], ['merged', '已合并'], ['returned', '已退回'], ['withdrawn', '已撤回']
  ];

  function renderListView() {
    var v = q('#view');
    if (!v) { return; }
    state.activeTab = 'list';
    state.hazardsStatus = 'loading';
    v.innerHTML = '<div class="adm-view">' + loadingHtml('加载事件列表…') + '</div>';
    API.listHazards({ size: 100, include_merged: true }).then(function (data) {
      if (!v.isConnected || state.activeTab !== 'list') { return; }
      state.hazards = (data && data.list) || [];
      state.hazardsStatus = 'ready';
      state.hazardsError = '';
      paintListShell();
    }).catch(function (e) {
      if (!v.isConnected || state.activeTab !== 'list') { return; }
      state.hazardsStatus = 'error';
      state.hazardsError = (e && e.message) || '请求失败';
      v.innerHTML = '<div class="adm-view">' + errorHtml(state.hazardsError, 'CH.admin.refreshList()') + '</div>';
    });
  }

  function refreshList() { renderListView(); }

  function paintListShell() {
    var v = q('#view');
    if (!v) { return; }
    var f = state.filters;
    var segs = STATUS_SEGMENTS.map(function (s) {
      return '<button class="adm-seg-item' + (f.status === s[0] ? ' active' : '') + '" onclick="CH.admin.setStatus(\'' + s[0] + '\')">' + s[1] + '</button>';
    }).join('');
    var sevOpts = '<option value="">全部等级</option>' + Object.keys(D.SEVERITIES).map(function (k) {
      return '<option value="' + k + '"' + (f.severity === k ? ' selected' : '') + '>' + esc(D.severityLabel(k)) + '</option>';
    }).join('');
    var catOpts = '<option value="">全部类别</option>' + Object.keys(D.CATEGORIES).map(function (k) {
      return '<option value="' + k + '"' + (f.category === k ? ' selected' : '') + '>' + esc(D.categoryLabel(k)) + '</option>';
    }).join('');
    v.innerHTML = '<div class="adm-view"><div class="adm-card">' +
      '<div class="adm-filter-bar"><div class="adm-seg">' + segs + '</div>' +
      '<div class="adm-filter-right">' +
      '<select class="adm-select" onchange="CH.admin.setSeverity(this.value)">' + sevOpts + '</select>' +
      '<select class="adm-select" onchange="CH.admin.setCategory(this.value)">' + catOpts + '</select>' +
      '<div class="adm-search"><input type="text" value="' + esc(f.q) + '" placeholder="搜索编号 / 标题 / 位置 / 上报人" oninput="CH.admin.setSearch(this.value)" /></div>' +
      '<label class="adm-check"><input type="checkbox"' + (f.overdue ? ' checked' : '') + ' onchange="CH.admin.setOverdue(this.checked)" /> 仅看超时</label>' +
      '</div></div>' +
      '<div id="admListBody"></div></div></div>';
    updateListTable();
  }

  function filteredHazards() {
    var f = state.filters;
    var kw = (f.q || '').trim().toLowerCase();
    return state.hazards.filter(function (h) {
      if (f.status === '') { if (h.status === 'merged') { return false; } }
      else if (h.status !== f.status) { return false; }
      if (f.severity && h.severity !== f.severity) { return false; }
      if (f.category && h.category !== f.category) { return false; }
      if (f.overdue && !isOverdue(h)) { return false; }
      if (kw) {
        var hay = [h.code, h.title, h.description, h.building_name, h.location_detail, h.reporter_name, h.assignee_name || ''].join(' ').toLowerCase();
        if (hay.indexOf(kw) < 0) { return false; }
      }
      return true;
    });
  }

  function updateListTable() {
    var body = q('#admListBody');
    if (!body) { return; }
    if (state.hazardsStatus === 'loading') {
      body.innerHTML = '<div class="adm-state" style="box-shadow:none">' + loadingHtml('加载事件列表…') + '</div>';
      return;
    }
    if (state.hazardsStatus === 'error') {
      body.innerHTML = errorHtml(state.hazardsError, 'CH.admin.refreshList()');
      return;
    }
    var list = filteredHazards();
    var totalPages = Math.max(1, Math.ceil(list.length / state.pageSize));
    if (state.page > totalPages) { state.page = totalPages; }
    if (state.page < 1) { state.page = 1; }
    var pageList = list.slice((state.page - 1) * state.pageSize, state.page * state.pageSize);

    if (!pageList.length) {
      body.innerHTML = '<div class="adm-state" style="box-shadow:none"><div class="adm-state-icon">📭</div>' +
        '<div class="adm-state-title">没有符合条件的事件</div>' +
        '<div class="adm-state-sub">试试调整筛选条件或清空搜索关键词</div></div>';
      return;
    }

    var rows = pageList.map(function (h) {
      var over = isOverdue(h);
      var title = '<div class="adm-t-title">' + esc(h.title) + '</div><div class="adm-t-desc">' + esc(h.description) + '</div>';
      var catSev = '<div class="adm-t-tags"><span class="badge" style="color:' + D.catColor(h.category) + '">' +
        esc(D.categoryLabel(h.category)) + '</span>' + sevBadge(h.severity) + prioBadge(h.priority) + '</div>';
      var loc = '<div>' + esc(h.building_name || '—') + '</div><div class="adm-t-desc">' + esc(h.location_detail || '—') + '</div>';
      var reporter = '<div class="adm-t-person"><span class="adm-mini-avatar">' + esc(initial(h.reporter_name)) + '</span>' + esc(h.reporter_name || '—') + '</div>';
      var assignee = h.assignee_name
        ? '<div class="adm-t-person"><span class="adm-mini-avatar agent">' + esc(initial(h.assignee_name)) + '</span>' + esc(h.assignee_name) + '</div>'
        : '<span class="muted">待派单</span>';
      var statusCell = '<div class="adm-t-tags">' + statusBadge(h.status) +
        (over ? '<span class="badge" style="color:var(--high)">已超时</span>' : '') + '</div>';
      var timeCell = '<span class="adm-t-time' + (over ? ' overdue' : '') + '">' + D.fmtTime(h.deadline_at) + '</span>' +
        (h.report_count > 1 ? '<div class="adm-t-desc">×' + h.report_count + ' 人上报</div>' : '');
      return '<tr tabindex="0" onkeydown="if(event.key===\'Enter\')this.click()" onclick="CH.admin.openDetail(' + h.id + ')">' +
        '<td><span class="adm-t-code">' + esc(h.code) + '</span></td>' +
        '<td>' + title + '</td>' +
        '<td>' + catSev + '</td>' +
        '<td>' + loc + '</td>' +
        '<td>' + reporter + '</td>' +
        '<td>' + assignee + '</td>' +
        '<td>' + statusCell + '</td>' +
        '<td>' + timeCell + '</td>' +
        '<td><span class="adm-row-arrow">›</span></td></tr>';
    }).join('');

    body.innerHTML = '<div class="adm-table-wrap"><table class="adm-table"><thead><tr>' +
      '<th>事件编号</th><th>隐患描述</th><th>类别 / 等级</th><th>楼栋 · 位置</th><th>上报人</th><th>处置人</th><th>状态</th><th>截止时间</th><th></th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<div class="adm-table-foot"><span class="muted small">共 ' + list.length + ' 条事件 · 第 ' + state.page + ' / ' + totalPages + ' 页</span>' +
      '<div class="adm-pager">' + pagerHtml(totalPages) + '</div></div>';
  }

  function pagerHtml(totalPages) {
    if (totalPages <= 1) { return ''; }
    var html = '<button onclick="CH.admin.goPage(' + (state.page - 1) + ')"' + (state.page <= 1 ? ' disabled' : '') + '>‹</button>';
    for (var i = 1; i <= totalPages; i++) {
      html += '<button class="' + (i === state.page ? 'active' : '') + '" onclick="CH.admin.goPage(' + i + ')">' + i + '</button>';
    }
    html += '<button onclick="CH.admin.goPage(' + (state.page + 1) + ')"' + (state.page >= totalPages ? ' disabled' : '') + '>›</button>';
    return html;
  }

  function setStatus(v) { state.filters.status = v; state.page = 1; paintListShell(); }
  function setSeverity(v) { state.filters.severity = v; state.page = 1; paintListShell(); }
  function setCategory(v) { state.filters.category = v; state.page = 1; paintListShell(); }
  function setOverdue(v) { state.filters.overdue = !!v; state.page = 1; paintListShell(); }
  var searchTimer = null;
  function setSearch(v) {
    state.filters.q = v || '';
    state.page = 1;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(function () { updateListTable(); }, 180);
  }
  function goPage(p) {
    var list = filteredHazards();
    var totalPages = Math.max(1, Math.ceil(list.length / state.pageSize));
    if (p < 1 || p > totalPages || p === state.page) { return; }
    state.page = p;
    updateListTable();
  }
  // ---------------- 校园地图 ----------------
  // 虚构示意图由 tools/build_campus_map.py 生成，百分比坐标仅用于界面定位。
  // 以 SVG 文本注入页面，使其跟随浅色 / 深色主题（admin.css 中的 --cm-* 变量）。
  var CAMPUS_MAP_PATH = 'assets/campus-map.html';
  var campusMapMarkup = null;
  var campusMapLoading = null;
  // 十处业务锚点以 data-building 标记，data-x / data-y 为相对图幅的百分比。
  var campusMapPositions = null;
  // 隐藏的 #cm-place-index 索引全部点位；无索引时直接显示业务楼栋，不聚合。
  var campusMapPlaces = null;
  var MAP_AREA_ORDER = ['dorm', 'teach', 'public', 'sport'];
  var MAP_AREA_LABEL = { dorm: '宿舍区', teach: '教学实验区', public: '公共服务区', sport: '体育区' };
  // 聚合网格（画布百分比，offset 用于贴合楼栋行列）：
  // 按 area 分别聚合，不跨区域合并。
  var MAP_GRID = {
    region: { w: 22, h: 20, ox: 14, oy: 17 },
    block: { w: 8, h: 8, ox: 7, oy: 3 }
  };

  // 无 data-* 时按名称匹配示意图锚点，再回退到后端 map_x / map_y。
  var BUILDING_MAP_POS = {
    '1教学楼': { x: 57.3, y: 14.0 },
    '2教学楼': { x: 70.9, y: 14.0 },
    '图书馆': { x: 57.3, y: 57.0 },
    '3实验楼': { x: 57.3, y: 36.4 },
    '2实验楼': { x: 70.9, y: 29.2 },
    '1宿': { x: 8.2, y: 14.4 },
    '2宿': { x: 16.0, y: 14.4 },
    '第一食堂': { x: 57.3, y: 65.6 },
    '体育馆': { x: 33.9, y: 83.9 },
    '行政楼': { x: 84.5, y: 83.4 }
  };
  function buildingPos(b) {
    var name = b && b.name;
    if (campusMapPositions && name && campusMapPositions[name]) { return campusMapPositions[name]; }
    var p = name && BUILDING_MAP_POS[name];
    if (p) { return p; }
    return { x: Number((b && b.map_x) || 0), y: Number((b && b.map_y) || 0) };
  }

  /** 同源静态资源地址：优先相对 admin.js 所在目录（浏览器同源托管 / Tauri 内置前端资源）。 */
  function resolveCampusMapUrl() {
    try {
      return new URL(CAMPUS_MAP_PATH, SCRIPT_BASE || location.href).href;
    } catch (e) {
      return CAMPUS_MAP_PATH;
    }
  }

  /** 只加载与网页一起分发的底图，用 HTML 解析器识别内联 SVG。 */
  function fetchCampusMapSvg() {
    return fetch(resolveCampusMapUrl(), { redirect: 'error' }).then(function (resp) {
      if (!resp.ok) { throw new Error('HTTP ' + resp.status); }
      return resp.text();
    }).then(function (text) {
      var fragment = document.createElement('template');
      fragment.innerHTML = text;
      var svg = fragment.content.firstElementChild;
      if (!svg || !svg.matches('svg.cm-plan') || fragment.content.childElementCount !== 1) {
        throw new Error('底图格式不正确');
      }
      return svg;
    });
  }

  /** 从 SVG 的 data-building / data-x / data-y 读取楼栋点位（百分比）；旧底图或解析失败返回空对象。 */
  function readCampusMapPositions(doc) {
    var out = {};
    try {
      function readPos(el) {
        if (!el) { return null; }
        var x = parseFloat(el.getAttribute('data-x'));
        var y = parseFloat(el.getAttribute('data-y'));
        if (!isFinite(x) || !isFinite(y)) { return null; }
        if (x < 0 || x > 100 || y < 0 || y > 100) { return null; }
        return { x: x, y: y };
      }
      var nodes = doc.querySelectorAll('[data-building]');
      for (var i = 0; i < nodes.length; i++) {
        var name = String(nodes[i].getAttribute('data-building') || '').trim();
        if (!name || out[name]) { continue; }
        var pos = readPos(nodes[i]);
        if (!pos && nodes[i].querySelector) { pos = readPos(nodes[i].querySelector('[data-x][data-y]')); }
        if (pos) { out[name] = pos; }
      }
    } catch (e) { /* 解析失败按旧底图处理 */ }
    return out;
  }

  /** 从隐藏楼栋索引读取 [data-place]（名称 / 百分比坐标 / 区域）；旧底图返回空数组。 */
  function readCampusMapPlaces(doc) {
    var out = [];
    var seen = {};
    try {
      var nodes = doc.querySelectorAll('[data-place]');
      for (var i = 0; i < nodes.length; i++) {
        var name = String(nodes[i].getAttribute('data-place') || '').trim();
        if (!name || seen[name]) { continue; }
        var x = parseFloat(nodes[i].getAttribute('data-x'));
        var y = parseFloat(nodes[i].getAttribute('data-y'));
        if (!isFinite(x) || !isFinite(y) || x < 0 || x > 100 || y < 0 || y > 100) { continue; }
        var area = String(nodes[i].getAttribute('data-area') || 'public');
        if (MAP_AREA_ORDER.indexOf(area) < 0) { area = 'public'; }
        seen[name] = true;
        out.push({ name: name, x: x, y: y, area: area });
      }
    } catch (e) { /* 解析失败按旧底图处理 */ }
    return out;
  }

  function loadCampusMap() {
    if (campusMapMarkup) { return Promise.resolve(campusMapMarkup); }
    if (campusMapLoading) { return campusMapLoading; }
    campusMapLoading = fetchCampusMapSvg().then(function (svg) {
      var positions = readCampusMapPositions(svg);
      campusMapPositions = Object.keys(positions).length ? positions : null;
      var places = readCampusMapPlaces(svg);
      campusMapPlaces = places.length ? places : null;
      campusMapMarkup = svg.outerHTML;
      campusMapLoading = null;
      return campusMapMarkup;
    }).catch(function (e) {
      campusMapLoading = null;
      throw e;
    });
    return campusMapLoading;
  }

  /** 底图不可用时保留业务楼栋标记，仍可点选查看明细。 */
  function campusBackgroundHtml() {
    if (campusMapMarkup) { return campusMapMarkup; }
    return '<p class="muted small" role="status">示意图未加载，仅显示业务楼栋点位</p>';
  }

  function renderMapView() {
    var v = q('#view');
    if (!v) { return; }
    cancelMapZoomAnim();
    state.activeTab = 'map';
    v.innerHTML = '<div class="adm-view">' + loadingHtml('加载校园地图…') + '</div>';
    Promise.all([
      API.overview(),
      API.listHazards({ size: 100, include_merged: true }),
      loadCampusMap().catch(function () { return null; })
    ]).then(function (res) {
      if (!v.isConnected || state.activeTab !== 'map') { return; }
      var ov = res[0];
      if (!ov || !ov.kpi) {
        state.overview = null;
        paintMapEmpty();
        return;
      }
      state.overview = ov;
      var hd = res[1];
      state.hazards = (hd && hd.list) || [];
      state.hazardsStatus = 'ready';
      paintMap();
    }).catch(function (e) {
      if (!v.isConnected || state.activeTab !== 'map') { return; }
      v.innerHTML = '<div class="adm-view">' + errorHtml((e && e.message) || '请求失败', 'CH.admin.refreshMap()') + '</div>';
    });
  }

  function refreshMap() { renderMapView(); }

  function paintMapEmpty() {
    cancelMapZoomAnim();
    var v = q('#view');
    if (!v) { return; }
    v.innerHTML = '<div class="adm-view">' + emptyHtml('🏫', '暂无楼栋数据', '后端未返回楼栋分布数据') + '</div>';
  }

  function mapRiskClass(b) {
    if ((b.high || 0) > 0) { return 'risk-high'; }
    if ((b.active || 0) > 0) { return 'risk-mid'; }
    return 'risk-none';
  }

  var MAP_ZOOM_LEVELS = [1, 1.25, 1.5, 2];
  // 拖动平移阈值（指针移动超过该像素数才进入平移，避免误触标记 / 聚合点点击）。
  var MAP_DRAG_THRESHOLD = 5;
  var MAP_ZOOM_MIN = 1;
  var MAP_ZOOM_MAX = 2;
  // 连续平滑缩放：滚轮 / 触控板只更新目标缩放，rAF 指数逼近；同一聚合层级内不重建覆盖层。
  var MAP_ZOOM_ANIM = { tau: 65, epsilon: 0.001 };
  // 鼠标滚轮一格（deltaY≈100px，deltaMode 归一化后）约 1.15 倍，约 5 格从 100% 到 200%；
  // 触控板小增量按同一指数比例连续累积；ctrl+wheel（捏合）使用更高灵敏度并阻止页面缩放。
  var MAP_WHEEL = { k: 0.0014, kPinch: 0.0025, minFactor: 0.5, maxFactor: 2 };
  // 动画状态：target=目标缩放，anchor=指针 client 坐标，nx/ny=该指针下地图归一化点。
  var zoomAnim = { active: false, raf: 0, last: 0, target: 1, anchor: null, nx: null, ny: null };

  function clampMapZoom(z) {
    var v = Number(z);
    if (!isFinite(v)) { return MAP_ZOOM_MIN; }
    if (v <= MAP_ZOOM_MIN + 1e-9) { return MAP_ZOOM_MIN; }
    if (v >= MAP_ZOOM_MAX - 1e-9) { return MAP_ZOOM_MAX; }
    return v;
  }

  function cancelMapZoomAnim() {
    if (zoomAnim.raf) {
      try { cancelAnimationFrame(zoomAnim.raf); } catch (e) { /* 忽略 */ }
      zoomAnim.raf = 0;
    }
    zoomAnim.active = false;
    zoomAnim.last = 0;
    zoomAnim.anchor = null;
    zoomAnim.nx = null;
    zoomAnim.ny = null;
  }

  function mapZoom() {
    var z = Number(state.mapZoom);
    return isFinite(z) && z >= MAP_ZOOM_MIN ? Math.min(MAP_ZOOM_MAX, z) : MAP_ZOOM_MIN;
  }

  function mapZoomText(z) { return Math.round(z * 100) + '%'; }

  /** 当前缩放层级：region=100% 区域汇总，block=125% 小片汇总，single=150%/200% 单栋。 */
  function mapLevel(z) {
    if (!campusMapPlaces || !campusMapPlaces.length) { return 'single'; }
    var zz = (z == null) ? mapZoom() : Number(z);
    if (!isFinite(zz)) { zz = 1; }
    if (zz <= 1.001) { return 'region'; }
    if (zz <= 1.251) { return 'block'; }
    return 'single';
  }

  function mapLevelHint(level) {
    if (!campusMapPlaces || !campusMapPlaces.length) { return '数字为隐患总数 · 悬停或聚焦查看楼名'; }
    if (level === 'region') { return '数字为隐患总数 · 当前按区域汇总'; }
    if (level === 'block') { return '数字为隐患总数 · 当前按小片汇总'; }
    return '数字为隐患总数 · 当前按单栋显示';
  }

  /** 点位：SVG 隐藏索引（56 个点位，含宿舍区与体育场）+ overview.buildings 统计；未匹配楼栋按 0 计。 */
  function mapPlaces() {
    var buildings = (state.overview && state.overview.buildings) || [];
    var byName = {};
    buildings.forEach(function (b) { if (b && b.name) { byName[String(b.name)] = b; } });
    if (campusMapPlaces && campusMapPlaces.length) {
      return campusMapPlaces.map(function (p, i) {
        var b = byName[p.name];
        if (b) {
          return {
            id: Number(b.id), name: p.name, x: p.x, y: p.y, area: p.area, project: true,
            total: Number(b.total) || 0, active: Number(b.active) || 0, high: Number(b.high) || 0,
            description: b.description || ''
          };
        }
        // 未关联业务楼栋的楼栋：统计为 0，用稳定的负 id 走同一套选中逻辑。
        return {
          id: -(i + 1), name: p.name, x: p.x, y: p.y, area: p.area, project: false,
          total: 0, active: 0, high: 0, description: '该楼栋暂无关联事件数据'
        };
      });
    }
    // 旧底图没有楼栋索引：回退为 10 个业务楼栋，保持原有 marker 行为。
    return buildings.map(function (b) {
      var pos = buildingPos(b);
      var x = Number(pos && pos.x), y = Number(pos && pos.y);
      return {
        id: Number(b.id), name: b.name, x: isFinite(x) ? x : 0, y: isFinite(y) ? y : 0,
        area: 'public', project: true, legacy: true,
        total: Number(b.total) || 0, active: Number(b.active) || 0, high: Number(b.high) || 0,
        description: b.description || ''
      };
    });
  }

  function findPlace(places, id) {
    var target = Number(id);
    if (!isFinite(target)) { return null; }
    for (var i = 0; i < places.length; i++) {
      if (Number(places[i].id) === target) { return places[i]; }
    }
    return null;
  }

  /** 各区域独立聚合，数字靠近组内最上排锚点，避开下方楼名。 */
  function clusterPlaces(places, level) {
    var grid = MAP_GRID[level];
    if (!grid) { return []; }
    var buckets = {};
    places.forEach(function (p) {
      var key = p.area + '|' + Math.floor((p.x + grid.ox) / grid.w) + '|' + Math.floor((p.y + grid.oy) / grid.h);
      if (!buckets[key]) { buckets[key] = { area: p.area, members: [] }; }
      buckets[key].members.push(p);
    });
    var out = [];
    Object.keys(buckets).forEach(function (key) {
      var bucket = buckets[key];
      var total = 0, active = 0, high = 0, sx = 0, top = 100;
      bucket.members.forEach(function (m) {
        total += m.total; active += m.active; high += m.high; sx += m.x; top = Math.min(top, m.y);
      });
      out.push({
        area: bucket.area, members: bucket.members, count: bucket.members.length,
        total: total, active: active, high: high,
        x: Math.round((sx / bucket.members.length) * 10) / 10,
        y: Math.max(0, Math.round((top - 1.3) * 10) / 10)
      });
    });
    out.sort(function (a, b) {
      return MAP_AREA_ORDER.indexOf(a.area) - MAP_AREA_ORDER.indexOf(b.area) || a.y - b.y || a.x - b.x;
    });
    return out;
  }

  function clusterSummary(c) {
    var parts = [(MAP_AREA_LABEL[c.area] || '其他区域') + '：' + c.count + ' 栋楼，共 ' + c.total + ' 件隐患'];
    if (c.high > 0) { parts.push('高危 ' + c.high + ' 件'); }
    if (c.active > 0) { parts.push('处置中 ' + c.active + ' 件'); }
    return parts.join('，');
  }

  function clusterHtml(c) {
    var summary = clusterSummary(c);
    var names = c.members.map(function (m) { return m.name; }).join(',');
    return '<button type="button" class="adm-map-cluster ' + mapRiskClass(c) + '"' +
      ' data-cluster-count="' + c.count + '" data-cluster-area="' + esc(c.area) + '"' +
      ' data-cluster-names="' + esc(names) + '" data-cluster-total="' + c.total + '"' +
      ' style="left:' + c.x + '%;top:' + c.y + '%"' +
      ' title="' + esc(summary + '（点击放大一级）') + '"' +
      ' aria-label="' + esc(summary + '，点击放大一级') + '"' +
      ' onclick="CH.admin.zoomMap(1)"><span class="cnt">' + c.total + '</span></button>';
  }

  /** 单栋 marker（新索引）：带 data-place / data-area；项目楼栋额外带 data-building-id。 */
  function placeMarkerHtml(p) {
    var selected = Number(state.selectedBuilding) === Number(p.id);
    var summary = markerSummary(p);
    var attrs = ' data-place="' + esc(p.name) + '" data-area="' + esc(p.area) + '" data-place-id="' + p.id + '"';
    if (p.project) { attrs += ' data-building-id="' + esc(p.id) + '" data-building-name="' + esc(p.name) + '"'; }
    return '<button type="button" class="adm-map-marker ' + mapRiskClass(p) + (selected ? ' selected' : '') + '"' + attrs +
      ' style="left:' + p.x + '%;top:' + p.y + '%"' +
      ' title="' + esc(summary + (p.project ? '（点击查看楼栋明细）' : '（该楼栋暂无事件）')) + '"' +
      ' aria-label="' + esc(summary + '，查看楼栋明细') + '"' +
      ' aria-pressed="' + (selected ? 'true' : 'false') + '"' +
      ' onclick="CH.admin.selectBuilding(' + p.id + ')">' +
      '<span class="pin"><span class="cnt">' + p.total + '</span><span class="name">' + esc(p.name) + '</span></span></button>';
  }

  function mapMarkersHtml(level, places) {
    if (!campusMapPlaces || !campusMapPlaces.length) {
      return ((state.overview && state.overview.buildings) || []).map(markerHtml).join('');
    }
    if (level === 'single') { return places.map(placeMarkerHtml).join(''); }
    return clusterPlaces(places, level).map(clusterHtml).join('');
  }

  /** 聚类层级侧栏：只展示区域汇总，不假装选中某栋楼。 */
  function mapClusterSideHtml(level, places) {
    var totals = {}, counts = {};
    MAP_AREA_ORDER.forEach(function (a) { totals[a] = 0; counts[a] = 0; });
    var grand = 0;
    places.forEach(function (p) {
      if (totals[p.area] === undefined) { totals[p.area] = 0; counts[p.area] = 0; }
      totals[p.area] += p.total; counts[p.area] += 1; grand += p.total;
    });
    var stats = MAP_AREA_ORDER.map(function (a) {
      return '<div class="adm-side-stat" data-area="' + a + '"><b>' + totals[a] + '</b><span>' +
        esc(MAP_AREA_LABEL[a]) + ' · ' + counts[a] + ' 栋</span></div>';
    }).join('');
    var hint = level === 'region'
      ? '点击地图上的数字放大一级，查看该区域内各小片的隐患数。'
      : '点击地图上的数字放大一级，查看各楼栋的隐患数。';
    return '<h3>' + (level === 'region' ? '区域汇总' : '小片汇总') + '</h3>' +
      '<div class="desc">' + hint + '</div>' +
      '<div class="adm-side-stats adm-map-area-stats">' + stats + '</div>' +
      '<div class="adm-map-sum-total">全部楼栋合计 <b>' + grand + '</b> 件隐患</div>';
  }

  /** 标记的可访问名称：楼名 + 隐患统计（常态只显示数字，楼名由 CSS 在悬停 / 聚焦时露出）。 */
  function markerSummary(b) {
    var parts = [(b.name || '') + '：共 ' + (b.total || 0) + ' 件隐患'];
    if ((b.high || 0) > 0) { parts.push('高危 ' + b.high + ' 件'); }
    if ((b.active || 0) > 0) { parts.push('处置中 ' + b.active + ' 件'); }
    return parts.join('，');
  }

  function markerHtml(b) {
    var pos = buildingPos(b);
    var x = Number(pos && pos.x);
    var y = Number(pos && pos.y);
    if (!isFinite(x)) { x = 0; }
    if (!isFinite(y)) { y = 0; }
    x = Math.max(0, Math.min(100, x));
    y = Math.max(0, Math.min(100, y));
    var selected = Number(state.selectedBuilding) === Number(b.id);
    var cls = mapRiskClass(b) + (selected ? ' selected' : '');
    var summary = markerSummary(b);
    return '<button type="button" class="adm-map-marker ' + cls + '" data-building-id="' + esc(b.id) + '" data-building-name="' + esc(b.name) + '"' +
      ' style="left:' + x + '%;top:' + y + '%"' +
      ' title="' + esc(summary + '（点击查看楼栋明细）') + '"' +
      ' aria-label="' + esc(summary + '，查看楼栋明细') + '"' +
      ' aria-pressed="' + (selected ? 'true' : 'false') + '"' +
      ' onclick="CH.admin.selectBuilding(' + b.id + ')">' +
      '<span class="pin"><span class="cnt">' + (b.total || 0) + '</span><span class="name">' + esc(b.name) + '</span></span></button>';
  }

  function mapToolsHtml() {
    var z = mapZoom();
    var max = MAP_ZOOM_LEVELS[MAP_ZOOM_LEVELS.length - 1];
    return '<div class="adm-map-tools" role="group" aria-label="地图缩放">' +
      '<button type="button" class="adm-map-zoom" data-zoom-action="out" title="缩小地图" aria-label="缩小地图" aria-controls="admCampusMap"' + (z <= 1.001 ? ' disabled' : '') + ' onclick="CH.admin.zoomMap(-1)">−</button>' +
      '<span class="adm-map-zoom-val" role="status" aria-live="polite" aria-atomic="true">' + mapZoomText(z) + '</span>' +
      '<button type="button" class="adm-map-zoom" data-zoom-action="in" title="放大地图" aria-label="放大地图" aria-controls="admCampusMap"' + (z >= max - 0.001 ? ' disabled' : '') + ' onclick="CH.admin.zoomMap(1)">+</button>' +
      '<button type="button" class="adm-map-zoom adm-map-zoom-reset" data-zoom-action="reset" title="还原地图为 100%" aria-label="还原地图缩放" aria-controls="admCampusMap" onclick="CH.admin.zoomMap(0)">还原</button>' +
      '</div>';
  }

  function syncMapZoomUi() {
    var z = mapZoom();
    var val = q('.adm-map-zoom-val');
    if (val) { val.textContent = mapZoomText(z); }
    var inBtn = q('.adm-map-zoom[data-zoom-action="in"]');
    var outBtn = q('.adm-map-zoom[data-zoom-action="out"]');
    var max = MAP_ZOOM_LEVELS[MAP_ZOOM_LEVELS.length - 1];
    if (inBtn) { inBtn.disabled = z >= max - 0.001; }
    if (outBtn) { outBtn.disabled = z <= 1.001; }
  }

  /**
   * 调整地图缩放：改变 .adm-campus-map 宽度。传入 anchor（clientX/clientY，如滚轮指针位置）
   * 时保持指针下的地图点不动；否则保留视图中心。放大后在 .map-scroll 内可拖动 / 滚动。
   */
  function setMapZoom(next, resetView, anchor) {
    cancelMapZoomAnim();
    var max = MAP_ZOOM_LEVELS[MAP_ZOOM_LEVELS.length - 1];
    var z = clampMapZoom(next);
    var map = q('#admCampusMap');
    var scroll = q('.map-scroll');
    if (!map) { state.mapZoom = z; return; }
    var oldW = map.offsetWidth || 1;
    var oldH = map.offsetHeight || 1;
    var before = map.getBoundingClientRect();
    var anchorX = null, anchorY = null;
    if (anchor && isFinite(anchor.clientX) && isFinite(anchor.clientY) && before.width > 0 && before.height > 0) {
      anchorX = (anchor.clientX - before.left) / before.width;
      anchorY = (anchor.clientY - before.top) / before.height;
    }
    var centerX = scroll ? (scroll.scrollLeft + scroll.clientWidth / 2) / oldW : 0.5;
    var centerY = scroll ? (scroll.scrollTop + scroll.clientHeight / 2) / oldH : 0.5;
    state.mapZoom = z;
    if (z <= 1.001) { map.style.width = ''; } else { map.style.width = (z * 100) + '%'; }
    map.setAttribute('data-zoom', String(z));
    if (scroll) { scroll.classList.toggle('is-zoomed', z > 1.001); }
    // 缩放档位切换聚合层级：原地重绘 marker / 聚类与侧栏，不重建地图、不丢滚动位置。
    renderMapOverlay();
    syncMapZoomUi();
    if (scroll) {
      if (resetView || z <= 1.001) {
        scroll.scrollLeft = 0;
        scroll.scrollTop = 0;
      } else if (anchorX !== null) {
        // 缩放后把指针下的同一点移回指针位置（scrollLeft/Top 由浏览器夹在合法范围）。
        var after = map.getBoundingClientRect();
        scroll.scrollLeft += (after.left + anchorX * after.width) - anchor.clientX;
        scroll.scrollTop += (after.top + anchorY * after.height) - anchor.clientY;
      } else {
        scroll.scrollLeft = Math.max(0, centerX * (map.offsetWidth || oldW) - scroll.clientWidth / 2);
        scroll.scrollTop = Math.max(0, centerY * (map.offsetHeight || oldH) - scroll.clientHeight / 2);
      }
    }
  }

  /** 应用一帧连续缩放：更新底图宽度 / data-zoom / 缩放 UI，并按指针锚点调整滚动；仅跨聚合层级时重建覆盖层。 */
  function applyMapZoomFrame(z, anchor, nx, ny) {
    var map = q('#admCampusMap');
    var scroll = q('.map-scroll');
    if (!map) { state.mapZoom = z; return; }
    state.mapZoom = z;
    if (z <= 1.001) { map.style.width = ''; } else { map.style.width = (z * 100) + '%'; }
    map.setAttribute('data-zoom', String(Math.round(z * 10000) / 10000));
    if (scroll) { scroll.classList.toggle('is-zoomed', z > 1.001); }
    if (scroll) {
      if (z <= 1.001) {
        scroll.scrollLeft = 0;
        scroll.scrollTop = 0;
      } else if (anchor && nx != null && ny != null) {
        // 缩放后把指针下的同一点移回指针位置（scrollLeft/Top 由浏览器夹在合法范围）。
        var after = map.getBoundingClientRect();
        scroll.scrollLeft += (after.left + nx * after.width) - anchor.clientX;
        scroll.scrollTop += (after.top + ny * after.height) - anchor.clientY;
      }
    }
    var level = mapLevel(z);
    if (map.getAttribute('data-map-level') !== level) { renderMapOverlay(); }
    syncMapZoomUi();
  }

  /** 连续缩放动画帧：指数平滑逼近目标；停止时 data-zoom 精确等于目标。 */
  function stepMapZoom(ts) {
    zoomAnim.raf = 0;
    var map = q('#admCampusMap');
    if (!zoomAnim.active || !map || !map.isConnected || state.activeTab !== 'map') {
      cancelMapZoomAnim();
      return;
    }
    var target = clampMapZoom(zoomAnim.target);
    var cur = mapZoom();
    if (zoomAnim.anchor && (zoomAnim.nx == null || zoomAnim.ny == null)) {
      var rect = map.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        zoomAnim.nx = (zoomAnim.anchor.clientX - rect.left) / rect.width;
        zoomAnim.ny = (zoomAnim.anchor.clientY - rect.top) / rect.height;
      }
    }
    var now = (typeof ts === 'number') ? ts : ((window.performance && performance.now) ? performance.now() : Date.now());
    var dt = zoomAnim.last ? Math.min(64, Math.max(1, now - zoomAnim.last)) : 16;
    zoomAnim.last = now;
    var alpha = 1 - Math.exp(-dt / MAP_ZOOM_ANIM.tau);
    var next = cur + (target - cur) * alpha;
    var done = Math.abs(target - next) < MAP_ZOOM_ANIM.epsilon;
    if (done) { next = target; }
    applyMapZoomFrame(next, zoomAnim.anchor, zoomAnim.nx, zoomAnim.ny);
    if (done) {
      state.mapZoom = target;
      map.setAttribute('data-zoom', String(target));
      zoomAnim.active = false;
      zoomAnim.anchor = null;
      zoomAnim.nx = null;
      zoomAnim.ny = null;
      zoomAnim.last = 0;
      return;
    }
    zoomAnim.raf = requestAnimationFrame(stepMapZoom);
  }

  /** 更新连续缩放目标并确保动画在跑；滚轮 / 触控板事件只调用这里，不直接跳变。 */
  function startMapZoomAnim(target, anchor) {
    var next = clampMapZoom(target);
    var map = q('#admCampusMap');
    if (!map) { state.mapZoom = next; return; }
    zoomAnim.target = next;
    if (anchor && isFinite(anchor.clientX) && isFinite(anchor.clientY)) {
      zoomAnim.anchor = { clientX: anchor.clientX, clientY: anchor.clientY };
      zoomAnim.nx = null;
      zoomAnim.ny = null;
    }
    if (!zoomAnim.active) {
      zoomAnim.active = true;
      zoomAnim.last = 0;
      zoomAnim.raf = requestAnimationFrame(stepMapZoom);
    }
  }

  /** delta > 0 放大一级；delta < 0 缩小一级；delta === 0 还原 100% 并回到左上角。 */
  function zoomMap(delta, anchor) {
    cancelMapZoomAnim();
    var cur = mapZoom();
    if (!delta) { setMapZoom(1, true); return; }
    var next = cur;
    if (delta > 0) {
      for (var i = 0; i < MAP_ZOOM_LEVELS.length; i++) {
        if (MAP_ZOOM_LEVELS[i] > cur + 0.001) { next = MAP_ZOOM_LEVELS[i]; break; }
      }
    } else {
      for (var j = MAP_ZOOM_LEVELS.length - 1; j >= 0; j--) {
        if (MAP_ZOOM_LEVELS[j] < cur - 0.001) { next = MAP_ZOOM_LEVELS[j]; break; }
      }
    }
    if (next !== cur) { setMapZoom(next, false, anchor); }
  }

  /**
   * 绑定地图交互（每次 paintMap 重建地图 DOM 后调用；旧节点随 innerHTML 移除即释放监听）：
   * - 按住拖动平移：pointer events，位移超过 MAP_DRAG_THRESHOLD 后 setPointerCapture，
   *   修改 .map-scroll 的 scrollLeft/Top；拖动后的合成 click 被捕获阶段拦截，不误触标记。
   * - 滚轮 / 触控板缩放：non-passive wheel（仅指针位于地图上时 preventDefault，阻止页面缩放 / 滚动），
   *   只更新目标缩放（按 deltaY 指数比例、deltaMode 归一化），由 rAF 动画平滑逼近并围绕指针锚定。
   */
  function bindMapInteractions() {
    var scroll = q('.map-scroll');
    var map = q('#admCampusMap');
    if (!scroll || !map || map.getAttribute('data-map-bound') === '1') { return; }
    map.setAttribute('data-map-bound', '1');

    // ---- 拖动平移 ----
    var drag = null;
    var suppressClickUntil = 0;
    function endDrag(e) {
      if (!drag || (e && e.pointerId !== drag.id)) { return; }
      var moved = drag.moved;
      var id = drag.id;
      drag = null;
      scroll.classList.remove('is-dragging');
      map.classList.remove('is-dragging');
      try {
        if (scroll.hasPointerCapture && scroll.hasPointerCapture(id)) { scroll.releasePointerCapture(id); }
      } catch (err) { /* 忽略：环境不支持 pointer capture 时仍可依赖 move/up 事件 */ }
      if (moved) { suppressClickUntil = Date.now() + 400; }
    }
    scroll.addEventListener('pointerdown', function (e) {
      if (drag || !e.isPrimary) { return; }
      if (e.pointerType === 'mouse' && e.button !== 0) { return; }
      suppressClickUntil = 0;
      drag = {
        id: e.pointerId, x: e.clientX, y: e.clientY,
        left: scroll.scrollLeft, top: scroll.scrollTop,
        moved: false,
        pan: scroll.scrollWidth > scroll.clientWidth + 1 || scroll.scrollHeight > scroll.clientHeight + 1
      };
    });
    scroll.addEventListener('pointermove', function (e) {
      if (!drag || e.pointerId !== drag.id) { return; }
      var dx = e.clientX - drag.x;
      var dy = e.clientY - drag.y;
      if (!drag.moved) {
        if (Math.abs(dx) < MAP_DRAG_THRESHOLD && Math.abs(dy) < MAP_DRAG_THRESHOLD) { return; }
        drag.moved = true;
        // 拖动时放弃指针锚点修正，避免缩放动画把用户手动平移的滚动位置拉回指针下。
        zoomAnim.anchor = null;
        zoomAnim.nx = null;
        zoomAnim.ny = null;
        // 无论当前是否有可平移空间都捕获指针：100% 拖动移出地图后松手仍能收到 pointerup，不会残留拖动状态。
        try {
          if (scroll.setPointerCapture) { scroll.setPointerCapture(e.pointerId); }
        } catch (err) { /* 忽略 */ }
        scroll.classList.add('is-dragging');
        map.classList.add('is-dragging');
      }
      if (drag.pan) {
        if (e.cancelable) { e.preventDefault(); }
        scroll.scrollLeft = drag.left - dx;
        scroll.scrollTop = drag.top - dy;
      }
    });
    scroll.addEventListener('pointerup', endDrag);
    scroll.addEventListener('pointercancel', endDrag);
    // 触摸指针原本隐式捕获在子节点上，改由 .map-scroll 捕获时子节点的 lostpointercapture 会冒泡过来，
    // 只有滚动容器自身丢失捕获才结束拖动（否则触摸拖动会在第一步后被误判结束）。
    scroll.addEventListener('lostpointercapture', function (e) {
      if (e.target === scroll) { endDrag(e); }
    });
    scroll.addEventListener('dragstart', function (e) { if (drag) { e.preventDefault(); } });
    // 拖动结束后的合成 click 不得触发楼栋 / 聚合点点击。
    scroll.addEventListener('click', function (e) {
      if (Date.now() < suppressClickUntil) {
        suppressClickUntil = 0;
        e.preventDefault();
        e.stopPropagation();
      }
    }, true);

    // ---- 滚轮 / 触控板连续缩放 ----
    scroll.addEventListener('wheel', function (e) {
      var mapEl = q('#admCampusMap');
      if (!mapEl) { return; }
      // 仅在指针位于地图上时才接管滚轮（阻止页面滚动 / 浏览器缩放）。
      if (!mapEl.contains(e.target)) { return; }
      if (e.cancelable) { e.preventDefault(); }
      var unit = e.deltaMode === 1 ? 16 : (e.deltaMode === 2 ? 100 : 1);
      var dy = (Number(e.deltaY) || 0) * unit;
      var dx = (Number(e.deltaX) || 0) * unit;
      if (!dy || Math.abs(dx) > Math.abs(dy)) { return; } // 横向滚轮忽略
      var k = e.ctrlKey ? MAP_WHEEL.kPinch : MAP_WHEEL.k;
      var factor = Math.exp(-dy * k);
      factor = Math.max(MAP_WHEEL.minFactor, Math.min(MAP_WHEEL.maxFactor, factor));
      var base = zoomAnim.active ? zoomAnim.target : mapZoom();
      var next = clampMapZoom(base * factor);
      if (Math.abs(next - base) < 1e-6) {
        if (zoomAnim.active) { zoomAnim.target = next; }
        return;
      }
      startMapZoomAnim(next, { clientX: e.clientX, clientY: e.clientY });
    }, { passive: false });
  }

  function paintMap() {
    var v = q('#view');
    if (!v || !state.overview) { return; }
    cancelMapZoomAnim();
    var buildings = state.overview.buildings || [];
    if (!buildings.length) {
      paintMapEmpty();
      return;
    }
    var z = mapZoom();
    var level = mapLevel(z);
    var places = mapPlaces();
    var selected = null;
    if (level === 'single') {
      selected = findPlace(places, state.selectedBuilding);
      if (!selected) {
        // 单栋层级保持原有逻辑：未选中时默认选中第一栋业务楼栋。
        state.selectedBuilding = buildings[0].id;
        selected = findPlace(places, state.selectedBuilding);
      }
    }

    var markers = mapMarkersHtml(level, places);

    var rank = buildings.slice().sort(function (a, b) {
      return (b.total || 0) - (a.total || 0) || (b.active || 0) - (a.active || 0);
    });
    var max = 1;
    rank.forEach(function (b) { max = Math.max(max, b.total || 0); });
    var rankHtml = rank.map(function (b) {
      var color = (b.high || 0) > 0 ? 'var(--high)' : ((b.active || 0) > 0 ? 'var(--warn)' : '#98A2B8');
      var isSel = level === 'single' && Number(state.selectedBuilding) === Number(b.id);
      return '<div role="button" tabindex="0" aria-pressed="' + (isSel ? 'true' : 'false') + '" data-building-id="' + esc(b.id) + '" onkeydown="if(event.key===\'Enter\')this.click()" class="adm-rank-item' + (isSel ? ' selected' : '') + '" onclick="CH.admin.selectBuilding(' + b.id + ')">' +
        '<div class="rn"><span>' + esc(b.name) + '</span><em>' + (b.total || 0) + ' 件</em></div>' +
        '<div class="rb"><i style="width:' + (((b.total || 0) / max) * 100) + '%;background:' + color + '"></i></div>' +
        '<div class="rm">活跃 ' + (b.active || 0) + ' · 高危 ' + (b.high || 0) + '</div></div>';
    }).join('');

    var zoomed = z > 1.001;
    var mapStyle = zoomed ? ' style="width:' + (z * 100) + '%"' : '';
    v.innerHTML = '<div class="adm-view">' +
      '<div class="adm-map-grid">' +
      '<div class="adm-card adm-map-card">' +
      '<div class="adm-card-head"><div><h3>楼栋分布</h3><p id="admMapHint">' + esc(mapLevelHint(level)) + '</p></div>' +
      mapToolsHtml() +
      '<div class="adm-legend"><span><i class="adm-dot" style="background:var(--high)"></i>有高危未闭环</span>' +
      '<span><i class="adm-dot" style="background:var(--warn)"></i>有处置中事件</span>' +
      '<span><i class="adm-dot" style="background:#98A2B8"></i>暂无活跃事件</span></div></div>' +
      '<div class="map-scroll' + (zoomed ? ' is-zoomed' : '') + '"><div class="adm-campus-map" id="admCampusMap" data-zoom="' + z + '" data-map-level="' + level + '"' + mapStyle + '>' + campusBackgroundHtml() + markers + '</div></div></div>' +
      '<div class="adm-card adm-map-side" id="admMapSide">' + (level === 'single' ? mapSideHtml(selected, buildings) : mapClusterSideHtml(level, places)) + '</div>' +
      '</div>' +
      '<div class="adm-card" style="margin-top:14px"><div class="adm-card-head"><h3>楼栋隐患排行</h3><span class="muted small">按事件总数排序</span></div>' +
      '<div class="adm-rank-grid">' + rankHtml + '</div></div>' +
      '</div>';
    syncMapZoomUi();
    bindMapInteractions();
  }

  /** 缩放层级变化后原地重绘覆盖层（聚类 / 单栋）、侧栏与头部提示，保留底图与滚动位置。 */
  function renderMapOverlay() {
    var map = q('#admCampusMap');
    if (!map || !state.overview) { return; }
    var buildings = state.overview.buildings || [];
    var z = mapZoom();
    var level = mapLevel(z);
    var places = mapPlaces();
    var selected = null;
    if (level === 'single') {
      selected = findPlace(places, state.selectedBuilding);
      if (!selected && buildings.length) {
        state.selectedBuilding = buildings[0].id;
        selected = findPlace(places, state.selectedBuilding);
      }
    }
    var old = map.querySelectorAll('.adm-map-marker, .adm-map-cluster');
    for (var i = 0; i < old.length; i++) {
      if (old[i].parentNode) { old[i].parentNode.removeChild(old[i]); }
    }
    var html = mapMarkersHtml(level, places);
    if (html) { map.insertAdjacentHTML('beforeend', html); }
    map.setAttribute('data-map-level', level);
    map.setAttribute('data-zoom', String(z));
    var hint = q('#admMapHint');
    if (hint) { hint.textContent = mapLevelHint(level); }
    var side = q('#admMapSide');
    if (side) { side.innerHTML = level === 'single' ? mapSideHtml(selected, buildings) : mapClusterSideHtml(level, places); }
    var ranks = document.querySelectorAll('.adm-rank-item[data-building-id]');
    for (var j = 0; j < ranks.length; j++) {
      var rankSel = level === 'single' && Number(ranks[j].getAttribute('data-building-id')) === Number(state.selectedBuilding);
      ranks[j].classList.toggle('selected', rankSel);
      ranks[j].setAttribute('aria-pressed', rankSel ? 'true' : 'false');
    }
  }

  function mapSideHtml(b, buildings) {
    if (!b) {
      return '<div class="adm-map-side-empty"><div class="emoji">🏫</div><h4>点击地图上的楼栋</h4><p class="muted">查看该楼栋的隐患明细与处置进展</p></div>';
    }
    var list = state.hazards.filter(function (h) { return h.building_id === b.id && h.status !== 'merged'; });
    var listHtml;
    if (!list.length) {
      listHtml = '<div class="muted small" style="padding:10px 0">该楼栋暂无隐患事件</div>';
    } else {
      listHtml = list.map(function (h) {
        return '<div class="adm-side-item" onclick="CH.admin.openDetail(' + h.id + ')">' +
          '<div class="st"><span class="name">' + esc(h.title) + '</span>' + statusBadge(h.status) + '</div>' +
          '<div class="meta">' + esc(h.code) + ' · ' + esc(h.location_detail || '—') + ' · ' + esc(D.severityLabel(h.severity)) + ' · ' + D.fmtTime(h.created_at) + '</div></div>';
      }).join('');
    }
    return '<h3>' + esc(b.name) + '</h3>' +
      '<div class="desc">' + esc(b.description || '') + '</div>' +
      '<div class="adm-side-stats">' +
      '<div class="adm-side-stat"><b>' + (b.total || 0) + '</b><span>累计事件</span></div>' +
      '<div class="adm-side-stat"><b style="color:var(--warn)">' + (b.active || 0) + '</b><span>处置中</span></div>' +
      '<div class="adm-side-stat"><b style="color:var(--high)">' + (b.high || 0) + '</b><span>高危事件</span></div>' +
      '</div><div class="adm-side-list">' + listHtml + '</div>';
  }

  /** 原地更新选中态：不重建地图 DOM，选点后保持滚动位置与缩放级别。 */
  function updateMapSelection() {
    var map = q('#admCampusMap');
    var side = q('#admMapSide');
    var buildings = (state.overview && state.overview.buildings) || [];
    if (!map || !side) { return false; }
    // 聚类层级没有“选中的单栋楼”，由 paintMap / renderMapOverlay 显示区域汇总。
    if (mapLevel(mapZoom()) !== 'single') { return false; }
    var places = mapPlaces();
    var selected = findPlace(places, state.selectedBuilding);
    if (!selected) { return false; }
    var markers = map.querySelectorAll('.adm-map-marker');
    for (var i = 0; i < markers.length; i++) {
      var markerId = markers[i].getAttribute('data-place-id');
      if (markerId == null) { markerId = markers[i].getAttribute('data-building-id'); }
      var isSel = Number(markerId) === Number(selected.id);
      markers[i].classList.toggle('selected', isSel);
      markers[i].setAttribute('aria-pressed', isSel ? 'true' : 'false');
    }
    side.innerHTML = mapSideHtml(selected, buildings);
    var ranks = document.querySelectorAll('.adm-rank-item[data-building-id]');
    for (var j = 0; j < ranks.length; j++) {
      var rankSel = Number(ranks[j].getAttribute('data-building-id')) === Number(selected.id);
      ranks[j].classList.toggle('selected', rankSel);
      ranks[j].setAttribute('aria-pressed', rankSel ? 'true' : 'false');
    }
    return true;
  }

  function selectBuilding(id) {
    state.selectedBuilding = Number(id);
    if (!updateMapSelection()) { paintMap(); }
  }

  // ---------------- 人工复核（有启用复核员时由复核员处理，否则由主管处理；超管兜底） ----------------
  var REVIEW_STATUS = { pending: '待处理', approved: '已通过', rejected: '已驳回', withdrawn: '已撤回' };
  var REVIEW_FILTERS = [['pending', '待处理'], ['approved', '已通过'], ['rejected', '已驳回'], ['withdrawn', '已撤回'], ['', '全部']];
  /** 复核回避：本人提交的申请、本人上报的问题都不能由本人复核，界面给出原因而不是直接隐藏。 */
  function reviewSelfNote(r) {
    var uid = Number(CH.state.userId);
    if (Number(r.requested_by) === uid) { return '本人提交的复核申请，不能自行复核'; }
    if (r.hazard_reporter_id !== undefined && r.hazard_reporter_id !== null && Number(r.hazard_reporter_id) === uid) {
      return '本人上报的问题，不能自行复核';
    }
    return '';
  }

  function renderReviewView() {
    var v = q('#view');
    if (!v) { return; }
    state.activeTab = 'reviews';
    if (!CH.perm.of().can_review_decide) {
      state.reviewsStatus = 'forbidden';
      v.innerHTML = '<div class="adm-view">' + emptyHtml('🔒', '无复核权限', '当前账号不负责复核处理') + '</div>';
      return;
    }
    state.reviewsStatus = 'loading';
    v.innerHTML = '<div class="adm-view">' + loadingHtml('加载复核队列…') + '</div>';
    API.listReviews(state.reviewFilter).then(function (list) {
      if (!v.isConnected || state.activeTab !== 'reviews') { return; }
      state.reviews = list || [];
      state.reviewsStatus = 'ready';
      state.reviewsError = '';
      paintReviews();
    }).catch(function (e) {
      if (!v.isConnected || state.activeTab !== 'reviews') { return; }
      state.reviewsStatus = 'error';
      state.reviewsError = (e && e.message) || '请求失败';
      v.innerHTML = '<div class="adm-view">' + errorHtml(state.reviewsError, 'CH.admin.refreshReviews()') + '</div>';
    });
  }

  function refreshReviews() { renderReviewView(); }
  function setReviewFilter(f) { state.reviewFilter = f || ''; renderReviewView(); }

  function paintReviews() {
    var v = q('#view');
    if (!v) { return; }
    var p = CH.perm.of();
    var ownerText = p.review_owner === 'reviewer' ? '当前由复核员处理复核'
      : (p.review_owner === 'supervisor' ? '当前无启用复核员，由主管处理复核' : '对 AI 处置有疑问的复核申请');
    var segs = REVIEW_FILTERS.map(function (f) {
      return '<button class="adm-seg-item' + (state.reviewFilter === f[0] ? ' active' : '') + '" onclick="CH.admin.setReviewFilter(\'' + f[0] + '\')">' + f[1] + '</button>';
    }).join('');
    var rows;
    if (!state.reviews.length) {
      rows = emptyHtml('📋', '暂无复核记录', state.reviewFilter === 'pending' ? '当前没有待处理的复核申请' : '换个筛选条件看看');
    } else {
      rows = state.reviews.map(function (r) {
        var st = r.status || '状态未知';
        var color = st === 'pending' ? 'var(--warn)' : (st === 'approved' ? 'var(--ok)' : 'var(--high)');
        var selfNote = st === 'pending' ? reviewSelfNote(r) : '';
        var side;
        if (st === 'pending' && selfNote) {
          side = '<div class="adm-review-side-stack"><div class="adm-t-desc own-lock">' + esc(selfNote) + '</div>' +
            (Number(r.requested_by) === Number(CH.state.userId) ? '<div class="adm-review-actions"><button class="btn ghost small" onclick="CHAPP.openWithdrawReview(' + r.id + ')">撤回复核申请</button></div>' : '') + '</div>';
        } else if (st === 'pending') {
          side = '<div class="adm-review-actions"><button class="btn primary small" onclick="CHAPP.openReviewDecision(' + r.id + ',true)">通过</button>' +
            '<button class="btn danger small" onclick="CHAPP.openReviewDecision(' + r.id + ',false)">驳回</button></div>';
        } else {
          side = '<div class="adm-t-desc">' + esc(r.decider_name || '') + (r.decided_at ? ' · ' + D.fmtTime(r.decided_at) : '') + '</div>';
        }
        return '<div class="adm-review-item' + (selfNote ? ' adm-review-locked' : '') + '">' +
          '<div class="adm-review-main">' +
          '<div class="adm-review-title"><span class="adm-t-code">' + esc(r.hazard_code || ('#' + r.hazard_id)) + '</span>' +
          '<button class="adm-link-btn" onclick="CH.admin.openDetail(' + r.hazard_id + ')">' + esc(r.hazard_title || ('事件 ' + r.hazard_id)) + '</button>' +
          '<span class="badge" style="color:' + color + '">' + esc(REVIEW_STATUS[st] || st) + '</span></div>' +
          '<div class="adm-recent-sub">发起人 ' + esc(r.requester_name || '—') + ' · ' + D.fmtTime(r.created_at) +
          (r.hazard_status ? ' · 事件状态 ' + esc(D.statusLabel(r.hazard_status)) : '') + '</div>' +
          '<div class="adm-review-reason">复核原因：' + esc(r.reason || '（未填写）') + '</div>' +
          (r.decision_note ? '<div class="adm-review-reason">处理意见：' + esc(r.decision_note) + '</div>' : '') +
          '</div><div class="adm-review-side">' + side + '</div></div>';
      }).join('');
    }
    v.innerHTML = '<div class="adm-view"><div class="adm-card">' +
      '<div class="adm-card-head"><div><h3>人工复核</h3><p>' + esc(ownerText) + '</p></div>' +
      '<div class="adm-seg">' + segs + '</div></div>' +
      '<div class="adm-review-list">' + rows + '</div></div></div>';
  }

  // ---------------- 督办 / 问责（仅 can_view_accountability：超管 / 主管） ----------------
  var ACCOUNTABILITY_FILTERS = [['', '全部'], ['pending', '待确认'], ['confirmed', '已确认'], ['waived', '已否决']];

  function flag(v) { return (CH.perm && CH.perm.flag) ? CH.perm.flag(v) : (v === true || v === 1 || v === '1' || v === 'true'); }
  function isSupervisorUser(u) { return !!u && flag(u.is_supervisor); }
  function isActiveUser(u) { return !!u && (!u.status || u.status === 'active'); }
  function userById(id) {
    var found = null;
    (state.users || []).forEach(function (u) { if (Number(u.id) === Number(id)) { found = u; } });
    return found;
  }

  function renderSupervisionView() {
    var v = q('#view');
    if (!v) { return; }
    state.activeTab = 'supervision';
    if (!CH.perm.of().can_view_accountability) {
      v.innerHTML = '<div class="adm-view">' + emptyHtml('🔒', '无督办权限', '当前账号无权查看督办与问责') + '</div>';
      return;
    }
    state.supStatus = 'loading';
    v.innerHTML = '<div class="adm-view">' + loadingHtml('加载督办与问责数据…') + '</div>';
    Promise.all([
      API.supervisionOverdue(),
      API.listAccountability(state.supFilter)
    ]).then(function (res) {
      if (!v.isConnected || state.activeTab !== 'supervision') { return; }
      state.supOverdue = res[0] || { total: 0, notified: 0, items: [] };
      state.supRecords = res[1] || [];
      state.supStatus = 'ready';
      state.supError = '';
      paintSupervision();
    }).catch(function (e) {
      if (!v.isConnected || state.activeTab !== 'supervision') { return; }
      state.supStatus = 'error';
      state.supError = (e && e.message) || '请求失败';
      v.innerHTML = '<div class="adm-view">' + errorHtml(state.supError, 'CH.admin.refreshSupervision()') + '</div>';
    });
  }

  function refreshSupervision() { renderSupervisionView(); }
  function setSupFilter(f) { state.supFilter = f || ''; renderSupervisionView(); }

  function paintSupervision() {
    var v = q('#view');
    if (!v) { return; }
    var p = CH.perm.of();
    var ov = state.supOverdue || { total: 0, notified: 0, items: [] };
    var items = ov.items || [];
    var overdueHtml;
    if (!items.length) {
      overdueHtml = '<div class="muted small" style="padding:10px 2px">当前没有逾期待验收事件。</div>';
    } else {
      overdueHtml = '<div class="adm-review-list">' + items.map(function (it, i) {
        var assignee = it.assignee_name || it.assignee || '—';
        var sups = (it.supervisors || []).join('、') || '—';
        var actions = '';
        if (p.can_supervise) {
          actions = '<div class="adm-review-actions">' +
            '<button class="btn primary small" onclick="CH.admin.openSuperviseByIndex(' + i + ',\'remind\')">督办提醒</button>' +
            '<button class="btn ghost small" onclick="CH.admin.openSuperviseByIndex(' + i + ',\'accountability\')">申请问责</button>' +
            '</div>';
        }
        return '<div class="adm-review-item">' +
          '<div class="adm-review-main">' +
          '<div class="adm-review-title"><span class="adm-t-code">' + esc(it.code || ('#' + it.id)) + '</span>' +
          '<button class="adm-link-btn" onclick="CH.admin.openDetail(' + it.id + ')">' + esc(it.title || ('事件 ' + it.id)) + '</button>' +
          '<span class="badge" style="color:var(--purple)">' + esc(D.statusLabel(it.status || 'reviewing')) + '</span>' +
          '<span class="badge" style="color:var(--high)">超时 ' + esc(String(it.overdue_hours != null ? it.overdue_hours : '—')) + ' 小时</span></div>' +
          '<div class="adm-recent-sub">责任部门：' + esc(it.department || '—') + ' · 处置人：' + esc(assignee) +
          ' · 截止：' + D.fmtTime(it.deadline_at) + ' · 督办主管：' + esc(sups) + '</div>' +
          '</div><div class="adm-review-side">' + actions + '</div></div>';
      }).join('') + '</div>';
    }

    var segs = ACCOUNTABILITY_FILTERS.map(function (f) {
      return '<button class="adm-seg-item' + (state.supFilter === f[0] ? ' active' : '') +
        '" onclick="CH.admin.setSupFilter(\'' + f[0] + '\')">' + f[1] + '</button>';
    }).join('');
    var recs = state.supRecords || [];
    var recHtml;
    if (!recs.length) {
      recHtml = '<div class="muted small" style="padding:10px 2px">暂无问责记录。</div>';
    } else {
      recHtml = '<div class="adm-review-list">' + recs.map(function (r) {
        var st = r.status || 'pending';
        var color = D.accountabilityColor(st);
        var side;
        if (st === 'pending' && p.can_confirm_accountability) {
          side = '<div class="adm-review-actions">' +
            '<button class="btn primary small" onclick="CH.admin.openAccountabilityDecision(' + r.id + ',true)">确认问责</button>' +
            '<button class="btn danger small" onclick="CH.admin.openAccountabilityDecision(' + r.id + ',false)">否决</button>' +
            '</div>';
        } else if (st === 'pending') {
          side = '<span class="muted small">待超管确认</span>';
        } else {
          side = '<div class="adm-t-desc">' + esc(r.confirmed_by_name || '') +
            (r.confirmed_at ? ' · ' + D.fmtTime(r.confirmed_at) : '') + '</div>';
        }
        return '<div class="adm-review-item">' +
          '<div class="adm-review-main">' +
          '<div class="adm-review-title"><span class="adm-t-code">' + esc(r.hazard_code || ('#' + r.hazard_id)) + '</span>' +
          '<button class="adm-link-btn" onclick="CH.admin.openDetail(' + r.hazard_id + ')">' + esc(r.hazard_title || ('事件 ' + r.hazard_id)) + '</button>' +
          '<span class="badge" style="color:' + color + '">' + esc(D.accountabilityStatusLabel(st)) + '</span></div>' +
          '<div class="adm-recent-sub">问责对象：' + esc(r.target_name || '—') + ' · 申请人：' + esc(r.requested_by_name || '—') +
          ' · ' + D.fmtTime(r.created_at) + '</div>' +
          '<div class="adm-review-reason">问责原因：' + esc(r.reason || '（未填写）') + '</div>' +
          (r.decision_note ? '<div class="adm-review-reason">处理意见：' + esc(r.decision_note) + '</div>' : '') +
          '</div><div class="adm-review-side">' + side + '</div></div>';
      }).join('') + '</div>';
    }

    var ovMeta = (ov.total || 0) + ' 件超时' +
      (ov.notified ? ' · 本次已提醒 ' + ov.notified + ' 位主管' : '') +
      (ov.generated_at ? ' · 生成于 ' + D.fmtTime(ov.generated_at) : '');
    v.innerHTML = '<div class="adm-view">' +
      '<div class="adm-card" style="margin-bottom:14px">' +
      '<div class="adm-card-head"><div><h3>逾期待验收事件</h3><p>' + esc(ovMeta) + '</p></div></div>' +
      overdueHtml + '</div>' +
      '<div class="adm-card">' +
      '<div class="adm-card-head"><div><h3>问责记录</h3><p>主管可查看；确认 / 否决仅超级管理员可操作</p></div>' +
      '<div class="adm-seg">' + segs + '</div></div>' +
      recHtml + '</div></div>';
  }

  function loadUsers() {
    if (state.users && state.users.length) { return Promise.resolve(state.users); }
    return API.listUsers().then(function (list) { state.users = list || []; return state.users; });
  }

  // ---------------- 账号 / 复核员设置（仅超级管理员） ----------------
  function renderAccountsView() {
    var v = q('#view');
    if (!v) { return; }
    state.activeTab = 'accounts';
    if (!CH.perm.of().can_manage_users) {
      v.innerHTML = '<div class="adm-view">' + emptyHtml('🔒', '无账号管理权限', '仅超级管理员可设置主管 / 复核员') + '</div>';
      return;
    }
    state.accountsStatus = 'loading';
    v.innerHTML = '<div class="adm-view">' + loadingHtml('加载账号与复核员设置…') + '</div>';
    API.listAdminUsers().then(function (list) {
      if (!v.isConnected || state.activeTab !== 'accounts') { return; }
      state.accounts = list || [];
      state.accountsStatus = 'ready';
      state.accountsError = '';
      paintAccounts();
    }).catch(function (e) {
      if (!v.isConnected || state.activeTab !== 'accounts') { return; }
      state.accountsStatus = 'error';
      state.accountsError = (e && e.message) || '请求失败';
      v.innerHTML = '<div class="adm-view">' + errorHtml(state.accountsError, 'CH.admin.refreshAccounts()') + '</div>';
    });
  }

  function refreshAccounts() { renderAccountsView(); }

  function activeReviewers() {
    return (state.accounts || []).filter(function (u) {
      return u.role === 'admin' && flag(u.is_reviewer) && (!u.status || u.status === 'active');
    });
  }

  function paintAccounts() {
    var v = q('#view');
    if (!v) { return; }
    var users = state.accounts || [];
    var admins = users.filter(function (u) { return u.role === 'admin'; });
    var reviewers = activeReviewers();
    var owner = reviewers.length
      ? '当前启用复核员：' + reviewers.map(function (u) { return u.name; }).join('、')
      : '当前未启用复核员，复核由主管处理';
    var html = '<div class="adm-view">' +
      '<div class="adm-card" style="margin-bottom:14px">' +
      '<div class="adm-card-head"><div><h3>复核员设置</h3>' +
      '<p>复核员存在时由复核员处理复核；不存在时由主管处理；超管始终兜底。</p></div></div>' +
      '<div class="adm-review-item"><div class="adm-review-main">' +
      '<div class="adm-review-title">当前复核归属</div>' +
      '<div class="adm-recent-sub">' + esc(owner) + '</div>' +
      '</div></div></div>' +
      '<div class="adm-card"><div class="adm-card-head"><div><h3>管理员 / 主管 / 复核员账号</h3>' +
      '<p>仅超级管理员可调整；账号管理在 Web 端，手机端已移除管理后台。</p></div></div>';
    if (!admins.length) {
      html += '<div class="muted small" style="padding:10px 2px">暂无管理员账号。</div>';
    } else {
      html += '<div class="adm-review-list">' + admins.map(function (u) {
        var isSuper = flag(u.is_super);
        var isSup = flag(u.is_supervisor);
        var isRev = flag(u.is_reviewer);
        var active = !u.status || u.status === 'active';
        var tags = '';
        if (isSuper) { tags += '<span class="badge" style="color:var(--primary)">超级管理员</span>'; }
        if (isSup) { tags += '<span class="badge" style="color:var(--warn)">主管</span>'; }
        if (isRev) { tags += '<span class="badge" style="color:var(--purple)">复核员</span>'; }
        if (!active) { tags += '<span class="badge" style="color:var(--high)">已停用</span>'; }
        var actions;
        if (isSuper) {
          actions = '<span class="muted small">超级管理员账号不可在此调整</span>';
        } else {
          actions = '<div class="adm-review-actions">' +
            '<button class="btn ghost small" onclick="CH.admin.toggleAccountFlag(' + Number(u.id) + ',\'is_supervisor\',' + (isSup ? 'false' : 'true') + ')">' + (isSup ? '取消主管' : '设为主管') + '</button>' +
            '<button class="btn ghost small" onclick="CH.admin.toggleAccountFlag(' + Number(u.id) + ',\'is_reviewer\',' + (isRev ? 'false' : 'true') + ')">' + (isRev ? '取消复核员' : '设为复核员') + '</button>' +
            '<button class="btn ghost small" onclick="CH.admin.toggleAccountStatus(' + Number(u.id) + ',\'' + (active ? 'disabled' : 'active') + '\')">' + (active ? '停用' : '启用') + '</button>' +
            '</div>';
        }
        return '<div class="adm-review-item"><div class="adm-review-main">' +
          '<div class="adm-review-title"><b>' + esc(u.name || '—') + '</b>' +
          '<span class="muted small">' + esc(u.username || '') + '</span>' + tags + '</div>' +
          '<div class="adm-recent-sub">' + esc(u.dept || '—') + (u.title ? ' · ' + esc(u.title) : '') + '</div>' +
          '</div><div class="adm-review-side">' + actions + '</div></div>';
      }).join('') + '</div>';
    }
    html += '</div></div>';
    v.innerHTML = html;
  }

  function toggleAccountFlag(id, key, value) {
    var body = {};
    body[key] = !!value;
    API.updateAdminUser(id, body).then(function () {
      toast(value ? '已启用' : '已取消');
      renderAccountsView();
    }).catch(function (e) {
      toast((e && e.message) || '更新失败');
    });
  }

  function toggleAccountStatus(id, status) {
    API.updateAdminUser(id, { status: status }).then(function () {
      toast(status === 'active' ? '账号已启用' : '账号已停用');
      renderAccountsView();
    }).catch(function (e) {
      toast((e && e.message) || '更新失败');
    });
  }

  function openSuperviseByIndex(index, mode) {
    var items = (state.supOverdue && state.supOverdue.items) || [];
    var it = items[index];
    if (!it) { return; }
    openSupervise(it, mode);
  }

  function openSupervise(it, mode) {
    if (!window.CHAPP || !window.CHAPP.openModal) { return; }
    loadUsers().then(function (users) {
      var active = users.filter(isActiveUser);
      var supervisors = active.filter(isSupervisorUser);
      var uid = (CH.state && CH.state.userId) || 0;
      var candidates, defaultId = 0;
      if (mode === 'accountability') {
        candidates = supervisors.filter(function (u) { return Number(u.id) !== Number(uid); });
        if (!candidates.length) { toast('当前没有可申请问责的其他主管'); return; }
        defaultId = candidates[0].id;
      } else {
        var assigneeId = Number(it.assignee_id || 0);
        var assignee = null;
        active.forEach(function (u) { if (Number(u.id) === assigneeId) { assignee = u; } });
        candidates = active.slice();
        candidates.sort(function (a, b) {
          var aa = Number(a.id) === assigneeId ? 0 : (a.role === 'agent' ? 1 : (isSupervisorUser(a) ? 2 : 3));
          var bb = Number(b.id) === assigneeId ? 0 : (b.role === 'agent' ? 1 : (isSupervisorUser(b) ? 2 : 3));
          return aa - bb || Number(a.id) - Number(b.id);
        });
        if (!candidates.length) { toast('当前没有可督办的启用账号'); return; }
        defaultId = assignee ? Number(assignee.id) : Number(candidates[0].id);
      }
      var opts = candidates.map(function (u) {
        var tags = [];
        if (u.role === 'agent') { tags.push('处置人'); }
        else if (isSupervisorUser(u)) { tags.push('主管'); }
        else if (u.role === 'admin') { tags.push('管理员'); }
        if (u.dept) { tags.push(u.dept); }
        return '<option value="' + Number(u.id) + '"' + (Number(u.id) === Number(defaultId) ? ' selected' : '') + '>' +
          esc(u.name) + (tags.length ? '（' + esc(tags.join(' · ')) + '）' : '') + '</option>';
      }).join('');
      var title = mode === 'accountability' ? '申请问责' : '发起督办提醒';
      var body = '<p class="muted small" style="margin-bottom:12px">事件 <span class="adm-t-code">' +
        esc(it.code || ('#' + it.id)) + '</span>「' + esc(it.title || '') + '」</p>' +
        '<label class="field"><span>督办对象</span><select id="sup-target" onchange="CH.admin.syncSuperviseForm(\'' + mode + '\')">' + opts + '</select></label>' +
        '<label class="field"><span>督办说明 *</span><textarea id="sup-note" maxlength="200" placeholder="请填写督办要求或时限"></textarea></label>' +
        '<label class="adm-check" style="margin-bottom:8px"><input type="checkbox" id="sup-acc" onchange="CH.admin.syncSuperviseForm(\'' + mode + '\')" /> 同时申请问责（仅主管对象可选）</label>' +
        '<div id="sup-acc-hint" class="small muted" style="margin-bottom:10px"></div>' +
        '<label class="field" id="sup-reason-field"><span>问责原因</span><textarea id="sup-reason" maxlength="200" placeholder="选填，默认同督办说明"></textarea></label>';
      window.CHAPP.openModal(title, body,
        '<button class="btn" onclick="CHAPP.closeModal()">取消</button>' +
        '<button class="btn primary" onclick="CH.admin.confirmSupervise(' + Number(it.id) + ',\'' + mode + '\')">' +
        (mode === 'accountability' ? '提交' : '发送督办') + '</button>');
      syncSuperviseForm(mode);
    }).catch(function (e) { toast((e && e.message) || '加载人员失败'); });
  }

  function syncSuperviseForm(mode) {
    var sel = q('#sup-target');
    if (!sel) { return; }
    var u = userById(sel.value);
    var canAcc = isSupervisorUser(u);
    var acc = q('#sup-acc'), reason = q('#sup-reason'), hint = q('#sup-acc-hint'), field = q('#sup-reason-field');
    if (acc) {
      acc.disabled = !canAcc;
      if (!canAcc) { acc.checked = false; }
      else if (mode === 'accountability') { acc.checked = true; }
    }
    var on = !!(acc && acc.checked && !acc.disabled);
    if (reason) { reason.disabled = !on; }
    if (field) { field.style.display = on ? '' : 'none'; }
    if (hint) {
      hint.textContent = canAcc
        ? '仅主管对象可申请问责：主管发起生成「待确认」记录；超管发起直接确认。'
        : '仅当督办对象为主管时可申请问责。';
    }
  }

  function confirmSupervise(hazardId, mode) {
    var sel = q('#sup-target'), noteEl = q('#sup-note'), accEl = q('#sup-acc'), reasonEl = q('#sup-reason');
    var targetId = sel ? parseInt(sel.value, 10) : 0;
    var note = ((noteEl && noteEl.value) || '').trim();
    if (!targetId) { return toast('请选择督办对象'); }
    if (!note) { return toast('请填写督办说明'); }
    var acc = !!(accEl && accEl.checked && !accEl.disabled);
    var reason = acc ? (((reasonEl && reasonEl.value) || '').trim()) : '';
    API.supervise(hazardId, {
      operator_id: (CH.state && CH.state.userId) || 0,
      target_user_id: targetId,
      note: note,
      request_accountability: acc,
      accountability_reason: reason
    }).then(function (res) {
      var rec = res && res.accountability;
      if (rec) {
        toast(rec.status === 'confirmed' ? '已发起督办并确认问责' : '已发起督办并提交问责申请');
      } else {
        toast('已发起督办提醒');
      }
      if (window.CHAPP && window.CHAPP.closeModal) { window.CHAPP.closeModal(); }
      refreshSupervision();
    }).catch(function (e) { toast((e && e.message) || '督办失败'); });
  }

  function openAccountabilityDecision(id, approve) {
    if (!window.CHAPP || !window.CHAPP.openModal) { return; }
    window.CHAPP.openModal(approve ? '确认问责' : '否决问责',
      '<p class="muted small" style="margin-bottom:12px">' +
      (approve ? '确认后将通知被问责的主管，并写入选定处理意见。' : '否决后该问责记录标记为「已否决」。') + '</p>' +
      '<label class="field"><span>' + (approve ? '处理意见（选填）' : '否决说明（选填）') +
      '</span><textarea id="acc-note" maxlength="200" placeholder="输入处理意见"></textarea></label>',
      '<button class="btn" onclick="CHAPP.closeModal()">取消</button>' +
      '<button class="btn ' + (approve ? 'primary' : 'danger') + '" onclick="CH.admin.confirmAccountability(' + Number(id) + ',' +
      (approve ? 'true' : 'false') + ')">' + (approve ? '确认问责' : '确认否决') + '</button>');
  }

  function confirmAccountability(id, approve) {
    var note = ((q('#acc-note') && q('#acc-note').value) || '').trim();
    API.decideAccountability(id, {
      operator_id: (CH.state && CH.state.userId) || 0,
      approve: !!approve,
      note: note
    }).then(function () {
      toast(approve ? '已确认问责' : '已否决问责');
      if (window.CHAPP && window.CHAPP.closeModal) { window.CHAPP.closeModal(); }
      refreshSupervision();
    }).catch(function (e) { toast((e && e.message) || '处理失败'); });
  }

  // ---------------- 处置人员 ----------------
  // 前端静态镜像，与 backend/app/rules.py::DISPATCH_RULES 保持一致
  var DISPATCH_RULES = {
    fire: { high: ['保卫处', 2], medium: ['保卫处', 4], low: ['保卫处', 8] },
    electric: { high: ['后勤保障部', 4], medium: ['后勤保障部', 8], low: ['后勤保障部', 24] },
    facility: { high: ['物业服务中心', 8], medium: ['物业服务中心', 24], low: ['物业服务中心', 48] },
    environment: { high: ['物业服务中心', 4], medium: ['物业服务中心', 12], low: ['物业服务中心', 24] },
    lab: { high: ['实验室管理中心', 2], medium: ['实验室管理中心', 8], low: ['实验室管理中心', 24] },
    traffic: { high: ['保卫处', 2], medium: ['保卫处', 6], low: ['保卫处', 24] },
    other: { high: ['学校办公室', 4], medium: ['学校办公室', 12], low: ['学校办公室', 24] }
  };

  function renderTeamView() {
    var v = q('#view');
    if (!v) { return; }
    state.activeTab = 'team';
    v.innerHTML = '<div class="adm-view">' + loadingHtml('加载处置人员…') + '</div>';
    API.overview().then(function (data) {
      if (!v.isConnected || state.activeTab !== 'team') { return; }
      if (!data || !data.kpi) {
        state.overview = null;
        v.innerHTML = '<div class="adm-view">' + emptyHtml('👥', '暂无处置人员数据', '后端未返回人员与规则数据') + '</div>';
        return;
      }
      state.overview = data;
      state.overviewStatus = 'ready';
      state.overviewError = '';
      paintTeam();
    }).catch(function (e) {
      if (!v.isConnected || state.activeTab !== 'team') { return; }
      v.innerHTML = '<div class="adm-view">' + errorHtml((e && e.message) || '请求失败', 'CH.admin.refreshTeam()') + '</div>';
    });
  }

  function refreshTeam() { renderTeamView(); }

  function paintTeam() {
    var v = q('#view');
    if (!v || !state.overview) { return; }
    var agents = state.overview.agents || [];
    var teamHtml;
    if (!agents.length) {
      teamHtml = emptyHtml('👥', '暂无处置人员', '后端未返回处置人员数据');
    } else {
      teamHtml = '<div class="adm-team-grid">' + agents.map(function (a) {
        var load = a.load || 0;
        var done = a.done || 0;
        var total = load + done;
        var pct = Math.min(100, Math.round((load / 4) * 100));
        var color = load >= 3 ? 'var(--high)' : (load >= 1 ? 'var(--primary)' : 'var(--ok)');
        var label = load >= 3 ? '较高' : (load >= 1 ? '适中' : '空闲');
        return '<div class="adm-team-card"><div class="banner"></div>' +
          '<div class="adm-team-avatar">' + esc(initial(a.name)) + '</div>' +
          '<div class="adm-team-name">' + esc(a.name) + '</div>' +
          '<div class="adm-team-dept">' + esc(a.dept || '') + ' · ' + esc(a.title || '处置人') + '</div>' +
          '<div class="adm-team-stats">' +
          '<div><b style="color:' + color + '">' + load + '</b><span>进行中</span></div>' +
          '<div><b>' + done + '</b><span>已归档</span></div>' +
          '<div><b>' + total + '</b><span>累计</span></div></div>' +
          '<div class="adm-load-bar"><i style="width:' + pct + '%;background:' + color + '"></i></div>' +
          '<div class="adm-load-label"><span>当前负载</span><span>' + label + '</span></div></div>';
      }).join('') + '</div>';
    }
    v.innerHTML = '<div class="adm-view">' + teamHtml +
      '<div class="adm-card" style="margin-top:14px">' +
      '<div class="adm-card-head"><h3>派单规则</h3><span class="muted small">责任部门 / 处置时限</span></div>' +
      ruleTableHtml() + '</div></div>';
  }

  function ruleTableHtml() {
    var rows = Object.keys(D.CATEGORIES).map(function (cat) {
      var r = DISPATCH_RULES[cat] || {};
      function cell(sev) {
        var item = r[sev];
        if (!item) { return '<td>—</td>'; }
        return '<td><b>' + esc(item[0]) + '</b><span class="adm-rule-hours">/ ' + esc(item[1]) + 'h</span></td>';
      }
      return '<tr><td><span class="adm-rule-cat">' + esc(D.categoryLabel(cat)) + '</span></td>' +
        cell('high') + cell('medium') + cell('low') + '</tr>';
    }).join('');
    return '<div class="adm-table-wrap"><table class="adm-rule-table"><thead><tr>' +
      '<th>隐患类别</th><th>' + esc(D.severityLabel('high')) + '</th><th>' + esc(D.severityLabel('medium')) + '</th><th>' + esc(D.severityLabel('low')) + '</th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>';
  }

  function show(tab) {
    var v = q('#view');
    if (!v) { return; }
    // 离开地图视图时还原缩放，避免其他看板 / 下次登录沿用上一次的放大状态。
    if (tab !== 'map') { cancelMapZoomAnim(); state.mapZoom = 1; }
    state.activeTab = tab;
    var c = v.closest ? v.closest('.container') : null;
    if (c) { c.classList.add('adm-wide'); }
    if (tab === 'list') { renderListView(); return; }
    if (tab === 'map') { renderMapView(); return; }
    if (tab === 'team') { renderTeamView(); return; }
    if (tab === 'reviews') { renderReviewView(); return; }
    if (tab === 'supervision') { renderSupervisionView(); return; }
    if (tab === 'accounts') { renderAccountsView(); return; }
    renderOverviewView();
  }

  var resizeTimer = null;
  window.addEventListener('resize', function () {
    if (!q('#admTrendChart') || state.activeTab !== 'overview' || !state.overview) { return; }
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if (state.activeTab === 'overview' && state.overview) { drawTrend(state.overview.trend || []); }
    }, 150);
  });

  CH.admin = {
    show: show,
    state: state,
    esc: esc,
    isOverdue: isOverdue,
    refreshOverview: refreshOverview,
    refreshList: refreshList,
    refreshMap: refreshMap,
    refreshReviews: refreshReviews,
    setReviewFilter: setReviewFilter, reviewSelfNote: reviewSelfNote,
    refreshSupervision: refreshSupervision,
    setSupFilter: setSupFilter,
    refreshAccounts: refreshAccounts,
    toggleAccountFlag: toggleAccountFlag,
    toggleAccountStatus: toggleAccountStatus,
    openSuperviseByIndex: openSuperviseByIndex,
    syncSuperviseForm: syncSuperviseForm,
    confirmSupervise: confirmSupervise,
    openAccountabilityDecision: openAccountabilityDecision,
    confirmAccountability: confirmAccountability,
    selectBuilding: selectBuilding,
    zoomMap: zoomMap,
    refreshTeam: refreshTeam,
    setStatus: setStatus, setSeverity: setSeverity, setCategory: setCategory,
    setSearch: setSearch, setOverdue: setOverdue, goPage: goPage,
    goTab: goTab,
    openDetail: openDetail
  };
})();
