/* 权限能力解析（零构建，挂载 window.CH.perm）
 *
 * 权限说明：
 * - 验收 / 派单 / 退回：主管、管理员或超管；本人上报的事件不可自行验收或退回；
 * - 复核处理：存在启用复核员时由复核员处理，不存在时由主管处理，超管兜底；
 * - 发起复核请求：非纯复核员均可（上报人 / 处置人 / 主管 / 管理员）；纯复核员不可；
 * - 账号管理：超管（全部）、管理员（非超管，管理所有非超管账号）、部门主管（本部门员工）；
 * - 操作记录：超管 / 管理员看全部账号，部门主管看本人及本部门员工；
 * - 配置 / 确认问责：仅超管。
 *
 * 解析顺序：
 * 1) 优先使用后端 login / auth/me 返回的 user.permissions（can_verify、can_dispatch、
 *    can_review_decide、can_request_review、can_manage_users、can_manage_config、
 *    can_view_audit、can_view_reports、can_view_sensors、can_set_priority、can_supervise、
 *    can_view_accountability、can_confirm_accountability、reviewer_active、review_owner）；
 * 2) 旧响应缺少 permissions 时回退到 role + is_super / is_admin / is_supervisor / is_reviewer flags；
 * 3) 更旧响应连 flags 都没有时，按 role === 'admin' 兼容旧口径（仅旧式“无细分身份”的管理员按旧管理员兼容；
 *    有 is_supervisor / is_reviewer 细分标志时仍按主管 / 复核员处理）。
 * 页面隐藏入口只是体验优化，真正的鉴权仍由后端强制执行。
 */
(function () {
  'use strict';
  var CH = window.CH || (window.CH = {});
  var FLAGS = ['is_super', 'is_admin', 'is_supervisor', 'is_reviewer'];
  var LEVEL_LABELS = {
    super_admin: '超级管理员', admin: '管理员', supervisor: '部门主管',
    reviewer: '复核员', agent: '处置人', reporter: '上报人'
  };

  function flag(v) { return v === true || v === 1 || v === '1' || v === 'true'; }
  function bool(v) { return v === true || v === 1 || v === '1'; }
  function hasField(obj, key) {
    return !!obj && Object.prototype.hasOwnProperty.call(obj, key) && obj[key] !== undefined && obj[key] !== null;
  }
  function pick(p, key, fallback) {
    if (!p || !Object.prototype.hasOwnProperty.call(p, key)) { return fallback; }
    var v = p[key];
    return (typeof v === 'boolean') ? v : bool(v);
  }
  function pickScope(p, key, fallback) {
    if (!p || !Object.prototype.hasOwnProperty.call(p, key)) { return fallback; }
    var v = p[key];
    return (typeof v === 'string' && v) ? v : fallback;
  }
  /** 非超管“管理员”标志：is_admin 字段优先；旧响应没有 is_admin 时仅 role=admin 且无其它细分身份才按旧管理员兼容。 */
  function adminFlag(user) {
    if (!user || flag(user.is_super)) { return false; }
    if (hasField(user, 'is_admin')) { return flag(user.is_admin); }
    return (user.role || '') === 'admin' && !flag(user.is_supervisor) && !flag(user.is_reviewer);
  }

  /** 解析用户能力；user 缺省时取当前会话用户。返回值始终是完整的布尔集合。 */
  function of(user) {
    if (!user) { user = (CH.state && CH.state.user) || {}; }
    var p = (user.permissions && typeof user.permissions === 'object') ? user.permissions : null;
    var role = user.role || '';
    var hasFlags = false;
    for (var i = 0; i < FLAGS.length; i++) {
      if (Object.prototype.hasOwnProperty.call(user, FLAGS[i]) && user[FLAGS[i]] !== undefined && user[FLAGS[i]] !== null) { hasFlags = true; }
    }
    var isSuper = flag(user.is_super);
    var isSupervisor = flag(user.is_supervisor);
    var isReviewer = flag(user.is_reviewer);
    var roleAdmin = role === 'admin';
    var isAdminFlag = adminFlag(user);
    // 纯复核员：复核员且既非超管也非管理员；管理员身份优先于复核员，避免“管理员兼复核员”被当成纯复核员。
    var pureReviewer = isReviewer && !isSuper && !isAdminFlag;
    // 旧口径回退：没有 permissions 时用 flags；连细分 flags 都没有的旧 role=admin 按旧式全权管理员兼容。
    var legacyPlainAdmin = roleAdmin && !hasField(user, 'is_admin') && !flag(user.is_super) && !flag(user.is_supervisor) && !flag(user.is_reviewer);
    var legacyManager = roleAdmin && (isSuper || isSupervisor || legacyPlainAdmin);
    // 复核身份本身不授予验收、派单或退回权限。
    var fallbackVerify = legacyManager;
    var fallbackDecide = legacyManager || isSuper || isSupervisor || isReviewer;
    var fallbackRequest = !pureReviewer;
    // 配置 / 确认问责仅超管；旧式无细分管理员保留旧兼容，但显式 is_admin 的非超管管理员不继承该权限。
    var fallbackSuper = isSuper || legacyPlainAdmin;
    var fallbackManageUsers = isSuper || isAdminFlag || isSupervisor;
    var fallbackManageAll = isSuper || isAdminFlag;
    var fallbackManageSupervisors = isSuper || isAdminFlag;
    var fallbackManageDept = isSuper || isAdminFlag || isSupervisor;
    var fallbackViewAllAudit = isSuper || isAdminFlag;
    // 未返回细分权限时，优先级、督办与问责查看均按派单权限回退。
    var fallbackPriority = legacyManager;
    var fallbackSupervise = legacyManager;
    var fallbackViewAccountability = legacyManager;
    var fallbackAccountScope = (isSuper || isAdminFlag) ? 'all' : (isSupervisor ? 'department' : 'none');
    var fallbackAuditScope = (isSuper || isAdminFlag) ? 'all' : (isSupervisor ? 'department' : 'none');
    var out = {
      can_verify: pick(p, 'can_verify', fallbackVerify),
      can_dispatch: pick(p, 'can_dispatch', fallbackVerify),
      can_set_priority: pick(p, 'can_set_priority', fallbackPriority),
      can_supervise: pick(p, 'can_supervise', fallbackSupervise),
      can_view_accountability: pick(p, 'can_view_accountability', fallbackViewAccountability),
      can_confirm_accountability: pick(p, 'can_confirm_accountability', fallbackSuper),
      can_review_decide: pick(p, 'can_review_decide', fallbackDecide),
      can_request_review: pick(p, 'can_request_review', fallbackRequest),
      can_manage_users: pick(p, 'can_manage_users', fallbackManageUsers),
      can_manage_all_users: pick(p, 'can_manage_all_users', fallbackManageAll),
      can_manage_supervisors: pick(p, 'can_manage_supervisors', fallbackManageSupervisors),
      can_manage_department_users: pick(p, 'can_manage_department_users', fallbackManageDept),
      can_manage_config: pick(p, 'can_manage_config', fallbackSuper),
      can_view_audit: pick(p, 'can_view_audit', fallbackManageUsers),
      can_view_all_audit: pick(p, 'can_view_all_audit', fallbackViewAllAudit),
      can_view_reports: pick(p, 'can_view_reports', legacyManager),
      // 员工需明确获准；未提供独立能力位的旧服务沿用管理身份判断。
      can_view_sensors: pick(p, 'can_view_sensors', isSuper || isAdminFlag || isSupervisor),
      account_scope: pickScope(p, 'account_scope', fallbackAccountScope),
      audit_scope: pickScope(p, 'audit_scope', fallbackAuditScope),
      reviewer_active: (p && typeof p.reviewer_active === 'boolean') ? p.reviewer_active : null,
      review_owner: (p && (p.review_owner === 'reviewer' || p.review_owner === 'supervisor')) ? p.review_owner : null,
      // 以下为标签 / 兜底判断用的原始身份信息
      role: role,
      is_admin: isAdminFlag,
      is_super: isSuper,
      is_supervisor: isSupervisor,
      is_reviewer: isReviewer,
      is_pure_reviewer: pureReviewer,
      has_permissions: !!p,
      has_flags: hasFlags
    };
    // 透传后端扩展的能力位，不覆盖已解析的字段。
    if (p) {
      for (var k in p) {
        if (!Object.prototype.hasOwnProperty.call(p, k)) { continue; }
        if (Object.prototype.hasOwnProperty.call(out, k)) { continue; }
        out[k] = (typeof p[k] === 'boolean') ? p[k] : p[k];
      }
    }
    return out;
  }

  function current() { return of(null); }
  function can(key) { return !!of(null)[key]; }

  /** 侧栏 / 详情页展示用的身份文案：区分超管 / 管理员 / 部门主管 / 复核员。 */
  function label(user) {
    if (!user) { user = (CH.state && CH.state.user) || {}; }
    var role = user.role || '';
    if (role !== 'admin') {
      return (CH.dict && CH.dict.roleLabel) ? CH.dict.roleLabel(role) : (role || '上报人');
    }
    var level = user.account_level;
    if (level && Object.prototype.hasOwnProperty.call(LEVEL_LABELS, level)) { return LEVEL_LABELS[level]; }
    if (flag(user.is_super)) { return '超级管理员'; }
    if (adminFlag(user)) { return '管理员'; }
    if (flag(user.is_supervisor)) { return '部门主管'; }
    if (flag(user.is_reviewer)) { return '复核员'; }
    // 显式 is_admin=0 且无其它细分身份的 role=admin：不按“管理员”展示。
    return '部门主管';
  }

  CH.perm = { of: of, current: current, can: can, label: label, flag: flag, isAdmin: adminFlag };
})();
