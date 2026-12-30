/**
 * 事件状态机与权限判定：与 backend/app/rules.py 的 STATUS_FLOW 一致。
 * 新增 returned（已退回）/ withdrawn（已撤回）两态；OPEN_STATUS 保持不变。
 */
import { Hazard, ReviewItem, UserInfo, UserPermissions } from './models';

export const OPEN_STATUS: string[] = ['pending', 'dispatched', 'processing', 'reviewing'];

/** 当前状态 -> 允许流转到的状态 */
export const STATUS_FLOW: Map<string, string[]> = new Map<string, string[]>([
  ['pending', ['dispatched', 'merged', 'returned', 'withdrawn']],
  ['dispatched', ['processing', 'merged', 'returned', 'withdrawn']],
  ['processing', ['reviewing', 'merged']],
  ['reviewing', ['closed', 'processing']],
  ['closed', []],
  ['merged', []],
  ['returned', ['pending', 'dispatched', 'withdrawn']],
  ['withdrawn', []]
]);

export function canTransit(from: string, to: string): boolean {
  const list: string[] | undefined = STATUS_FLOW.get(from);
  if (list === undefined) {
    return false;
  }
  return list.indexOf(to) >= 0;
}

export function isOpenStatus(status: string): boolean {
  return OPEN_STATUS.indexOf(status) >= 0;
}

/** 超时判定：仅未闭环状态；overdue 标记优先；deadline 解析失败返回 false */
export function isOverdue(h: Hazard): boolean {
  if (!isOpenStatus(h.status)) {
    return false;
  }
  if (h.overdue === true) {
    return true;
  }
  if (!h.deadline_at || h.deadline_at.length === 0) {
    return false;
  }
  const deadlineMs: number = Date.parse(h.deadline_at);
  if (Number.isNaN(deadlineMs)) {
    return false;
  }
  return deadlineMs < Date.now();
}

export function canAccept(user: UserInfo, h: Hazard): boolean {
  return h.status === 'dispatched' && h.assignee_id === user.id;
}

export function canRectify(user: UserInfo, h: Hazard): boolean {
  return h.status === 'processing' && h.assignee_id === user.id;
}

function permissionsOf(user: UserInfo): UserPermissions | null {
  const p: UserPermissions | undefined = user.permissions;
  return p !== undefined && p !== null ? p : null;
}

function flagOn(value: number | undefined): boolean {
  return value === 1;
}

/** 超级管理员（is_super） */
export function isSuper(user: UserInfo): boolean {
  return flagOn(user.is_super);
}

/** 主管 / 部门负责人（is_supervisor） */
export function isSupervisor(user: UserInfo): boolean {
  return flagOn(user.is_supervisor);
}

/** 复核员（is_reviewer） */
export function isReviewer(user: UserInfo): boolean {
  return flagOn(user.is_reviewer);
}

/**
 * 主管或超管：可验收、派单、退回（permissions 优先，缺失时回退 flags）。
 * 处置人、纯复核员均不是 manager。
 */
export function isManager(user: UserInfo): boolean {
  const p: UserPermissions | null = permissionsOf(user);
  if (p !== null) {
    return p.can_verify === true || p.can_dispatch === true;
  }
  return isSuper(user) || isSupervisor(user);
}

/** 纯复核员：is_reviewer=1 且非超管（超管保留最高权限兜底） */
export function isPureReviewer(user: UserInfo): boolean {
  return isReviewer(user) && !isSuper(user);
}

/** 发起复核请求：非纯复核员均可（permissions 优先，缺失时回退 flags） */
export function canRequestReview(user: UserInfo): boolean {
  const p: UserPermissions | null = permissionsOf(user);
  if (p !== null) {
    return p.can_request_review === true;
  }
  return !isPureReviewer(user);
}

/** 整改验收：仅主管或超管；处置人、纯复核员不可 */
export function canReview(user: UserInfo, h: Hazard): boolean {
  if (h.status !== 'reviewing') {
    return false;
  }
  // 任何角色（含主管、管理员、超管）都不能验收本人上报的事件。
  if (h.reporter_id === user.id) {
    return false;
  }
  return isManager(user);
}

/** 人工派单 / 改派：仅主管或超管 */
export function canDispatch(user: UserInfo, h: Hazard): boolean {
  if (!isManager(user)) {
    return false;
  }
  return h.status === 'pending' || h.status === 'dispatched';
}

/** 退回补充：仅主管或超管；仅 pending / dispatched */
export function canReturn(user: UserInfo, h: Hazard): boolean {
  if (!isManager(user)) {
    return false;
  }
  // 不能退回本人上报的事件，避免自行决定补充要求。
  if (h.reporter_id === user.id) {
    return false;
  }
  return h.status === 'pending' || h.status === 'dispatched';
}

/** 上报人撤回：仅本人，待派单 / 已派单未接单 / 已退回；多人合并主单不可撤 */
export function canWithdraw(user: UserInfo, h: Hazard): boolean {
  if (h.reporter_id !== user.id) {
    return false;
  }
  if ((h.report_count ?? 1) > 1) {
    return false;
  }
  return h.status === 'pending' || h.status === 'dispatched' || h.status === 'returned';
}

/** 上报人重提：仅本人 returned */
export function canResubmit(user: UserInfo, h: Hazard): boolean {
  return h.status === 'returned' && h.reporter_id === user.id;
}

/** 本人上报不可撤回时的原因提示；允许撤回或非本人时返回空串 */
export function withdrawBlockReason(user: UserInfo, h: Hazard): string {
  if (h.reporter_id !== user.id) {
    return '';
  }
  if ((h.report_count ?? 1) > 1) {
    return '该事件已有 ' + (h.report_count ?? 1).toString() + ' 人上报，为保护合并记录不能撤回';
  }
  if (h.status === 'pending' || h.status === 'dispatched' || h.status === 'returned') {
    return '';
  }
  if (h.status === 'processing') {
    return '事件已被接单处理中，不能撤回上报；如需终止请联系主管处理。';
  }
  if (h.status === 'reviewing') {
    return '事件已提交整改、等待验收，不能撤回上报。';
  }
  if (h.status === 'closed') {
    return '事件已验收归档，不能撤回上报。';
  }
  if (h.status === 'merged') {
    return '该上报已合并到主事件，不能单独撤回。';
  }
  return h.status === 'withdrawn' ? '' : '当前状态不可撤回上报。';
}

/** 复核决策：不能处理本人提交的申请，也不能处理本人上报工单的申请（含超管）；旧服务缺失 reporter 字段时仅能确认非本人发起 */
export function canDecideReview(user: UserInfo, review: ReviewItem): boolean {
  if (review.status !== 'pending' || review.requested_by === user.id) {
    return false;
  }
  if (review.hazard_reporter_id !== undefined && review.hazard_reporter_id !== null &&
    review.hazard_reporter_id === user.id) {
    return false;
  }
  return true;
}

/** 本人待处理复核申请可撤回（与后端 GET /reviews/mine 的 requested_by 口径一致） */
export function canWithdrawReview(user: UserInfo, review: ReviewItem): boolean {
  return review.status === 'pending' && review.requested_by === user.id;
}

export function hasAnyAction(user: UserInfo, h: Hazard): boolean {
  return canAccept(user, h) || canRectify(user, h) || canReview(user, h) || canDispatch(user, h) ||
    canReturn(user, h) || canWithdraw(user, h) || canResubmit(user, h);
}
