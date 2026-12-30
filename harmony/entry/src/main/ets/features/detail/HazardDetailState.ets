/**
 * 事件详情状态持有者：加载 / 派生权限 / 四个动作 / 派单（含采用建议预填）/ 评论。
 * 审核辅助：审核角色判定、历次整改提交（rectify_history，兼容旧后端缺失）、审核精简视图与时间轴过滤。
 * 每次变更后触发小组件刷新与实况窗更新；页面只渲染与转发事件。
 */
import { common } from '@kit.AbilityKit';
import {
  Hazard, HazardDetail, LastRectify, RectifyHistoryItem, ReviewItem, TimelineEvent, UserInfo, emptyHazardDetail,
  emptyUser, lastRectifyOf, rectifyHistoryOf
} from '../../domain/models';
import {
  canAccept, canDispatch, canRectify, canResubmit, canReturn, canReview, canWithdraw, canWithdrawReview,
  hasAnyAction, isOverdue, isManager, isSuper, isSupervisor, withdrawBlockReason
} from '../../domain/status';
import { AssignmentRecommendation, recommendationOf } from '../../domain/models';
import { effectivePriority } from '../../domain/dictionary';
import { AppError } from '../../domain/errors';
import { getRepository } from '../../data/repository';
import { extractRuleText } from '../../ui/format';
import { WidgetRefresher } from '../../system/widget/WidgetRefresher';
import { LiveViewBridge } from '../../system/liveview/LiveViewBridge';

export class DispatchPrefill {
  assigneeId: number;
  hours: number;
  department: string;

  constructor(assigneeId: number, hours: number, department: string) {
    this.assigneeId = assigneeId;
    this.hours = hours;
    this.department = department;
  }
}

/**
 * 审核精简视图的时间轴过滤：去掉 AI 研判（ai_classified）与自动派单引擎记录，
 * 保留人工提交 / 整改提交 / 验收 / 评论 / 派单（人工）等（与 Web 审核视图口径一致）。
 */
function isReviewHiddenEvent(event: TimelineEvent): boolean {
  if (event.action === 'ai_classified') {
    return true;
  }
  if (event.action === 'dispatched') {
    return event.actor_name === '自动派单引擎' || event.actor_id === null;
  }
  return false;
}

export class HazardDetailState {
  user: UserInfo | null = null;
  detail: HazardDetail | null = null;
  loading: boolean = true;
  errorMsg: string = '';
  busy: boolean = false;
  agents: UserInfo[] = [];
  agentsLoading: boolean = false;
  agentsError: string = '';
  /** 本人已提交的人工复核申请（仅 GET /reviews/mine；旧服务不支持时为 null） */
  myReviews: ReviewItem[] | null = null;
  reviewsLoading: boolean = false;
  reviewsError: string = '';
  private loadVersion: number = 0;

  init(user: UserInfo): void {
    this.user = user;
  }

  data(): HazardDetail {
    return this.detail !== null ? this.detail : emptyHazardDetail();
  }

  private currentUser(): UserInfo {
    return this.user !== null ? this.user : emptyUser();
  }

  /** 离开详情后，即使旧请求刚好成功，也不能把没有展示过的事件标为已读。 */
  cancelLoad(): void {
    this.loadVersion++;
  }

  async load(ctx: common.UIAbilityContext, hazardId: number, showLoading: boolean): Promise<boolean> {
    const version: number = ++this.loadVersion;
    const userId: number = this.currentUser().id;
    if (showLoading) {
      this.loading = true;
    }
    this.errorMsg = '';
    try {
      const detail: HazardDetail = await getRepository().getDetail(userId, hazardId);
      if (version !== this.loadVersion || userId !== this.currentUser().id) {
        return false;
      }
      if (detail.hazard.id !== hazardId) {
        throw new AppError('事件详情与请求不符，请重试');
      }
      this.detail = detail;
      this.loading = false;
      return true;
    } catch (e) {
      if (version === this.loadVersion && userId === this.currentUser().id) {
        const err = e as AppError;
        this.errorMsg = err.message;
        this.loading = false;
      }
      return false;
    }
  }

  ruleText(): string {
    const d: HazardDetail = this.data();
    for (let i = 0; i < d.timeline.length; i++) {
      if (d.timeline[i].action === 'dispatched') {
        return extractRuleText(d.timeline[i].content);
      }
    }
    return '';
  }

  canAcceptNow(): boolean {
    return canAccept(this.currentUser(), this.data().hazard);
  }

  canRectifyNow(): boolean {
    return canRectify(this.currentUser(), this.data().hazard);
  }

  /** 「继续上次整改」：处理中且存在被驳回的整改快照 */
  canContinueRectify(): boolean {
    if (!this.canRectifyNow()) {
      return false;
    }
    const lr: LastRectify = lastRectifyOf(this.data());
    return lr.exist;
  }

  lastRectify(): LastRectify {
    return lastRectifyOf(this.data());
  }

  canReviewNow(): boolean {
    return canReview(this.currentUser(), this.data().hazard);
  }

  /**
   * 主管（is_supervisor=1 且非超管）：详情页隐藏整张 AI 研判/决策卡片（不是只隐藏“处置建议”小节）。
   * 风险等级标签、时间轴、照片等其余内容照常展示。
   */
  isSupervisorOnly(): boolean {
    const u: UserInfo = this.currentUser();
    return isSupervisor(u) && !isSuper(u);
  }

  /**
   * 审核角色（主管 / 管理员 / 超管）：优先 permissions 的 can_verify/can_dispatch，缺失回退 flags。
   * 纯复核员（is_reviewer=1 且非主管、非超管）不是审核角色，不会进入审核精简视图。
   */
  isManagerNow(): boolean {
    const u: UserInfo = this.currentUser();
    return isManager(u) || isSuper(u) || isSupervisor(u);
  }

  /** 历次整改提交（旧后端缺失 rectify_history 时返回空数组） */
  rectifyHistory(): RectifyHistoryItem[] {
    return rectifyHistoryOf(this.data());
  }

  /** 是否可展示整改对比卡：至少两次整改提交（length < 2 不显示） */
  hasRectifyCompare(): boolean {
    return this.rectifyHistory().length >= 2;
  }

  /**
   * 审核精简视图：审核角色 且（待验收 reviewing 或 已有 >=2 次整改提交）。
   * 处置人接单前精简、上报人 ReporterDetail 等其它角色/场景返回 false，保持现有详情内容。
   */
  isReviewMode(): boolean {
    if (!this.isManagerNow()) {
      return false;
    }
    const h: Hazard = this.data().hazard;
    return h.status === 'reviewing' || this.hasRectifyCompare();
  }

  /** 审核精简视图“更多信息”展开后的时间轴：过滤 AI 分类与自动派单引擎事件 */
  reviewTimeline(): TimelineEvent[] {
    return this.data().timeline.filter((event: TimelineEvent) => !isReviewHiddenEvent(event));
  }

  /**
   * 发起人工复核入口：优先后端下发的 permissions.can_request_review（登录 / auth/me 返回）；
   * 字段缺失（旧会话 / 旧后端）时回退 flags：纯复核员（is_reviewer=1 且非主管、非超管）隐藏，其余角色可见。
   */
  canRequestReviewNow(): boolean {
    const u: UserInfo = this.currentUser();
    const perms = u.permissions;
    if (perms !== undefined && perms !== null) {
      const flag: boolean | undefined = perms.can_request_review;
      if (flag !== undefined && flag !== null) {
        return flag === true;
      }
    }
    const pureReviewer: boolean = u.is_reviewer === 1 && u.is_supervisor !== 1 && u.is_super !== 1;
    return !pureReviewer;
  }

  /**
   * 处置人接单前精简视图：本人是处置人、事件已派单（dispatched）且尚未接单。
   * 此时详情页只保留事件信息卡、现场照片、合并/超时提示与“接单”按钮；接单后恢复完整详情。
   */
  isAcceptOnlyView(): boolean {
    const u: UserInfo = this.currentUser();
    const h: Hazard = this.data().hazard;
    return u.role === 'agent' && h.status === 'dispatched' && h.assignee_id === u.id;
  }

  canDispatchNow(): boolean {
    return canDispatch(this.currentUser(), this.data().hazard);
  }

  /** 管理员退回补充入口（pending / dispatched） */
  canReturnNow(): boolean {
    return canReturn(this.currentUser(), this.data().hazard);
  }

  /** 上报人重新上报入口（returned） */
  canResubmitNow(): boolean {
    return canResubmit(this.currentUser(), this.data().hazard);
  }

  /** 上报人撤回入口（本人 pending） */
  canWithdrawNow(): boolean {
    return canWithdraw(this.currentUser(), this.data().hazard);
  }

  /** 本人上报但当前不能撤回时的原因；允许撤回或非本人时为空串 */
  withdrawHintNow(): string {
    return withdrawBlockReason(this.currentUser(), this.data().hazard);
  }

  /** 已提交的本人待处理复核申请（用于撤回复核） */
  pendingMyReviews(): ReviewItem[] {
    if (this.myReviews === null) {
      return [];
    }
    return this.myReviews.filter((r: ReviewItem) => canWithdrawReview(this.currentUser(), r) &&
      r.hazard_id === this.data().hazard.id);
  }

  /** 打开详情后加载相关复核信息；旧服务不支持时仅禁用该功能，不阻断查看事件 */
  async loadOwnReviews(): Promise<boolean> {
    const userId: number = this.currentUser().id;
    if (userId <= 0) {
      return false;
    }
    this.reviewsLoading = true;
    this.reviewsError = '';
    const minePromise: Promise<ReviewItem[] | null> = getRepository().myReviewRequests(userId)
      .catch((err: Error) => {
        if (err instanceof AppError && (err.code === 40400 || err.code === 40500 ||
          err.code === 404 || err.code === 405)) {
          return null as ReviewItem[] | null;
        }
        this.reviewsError = '复核申请加载失败：' + err.message;
        return null as ReviewItem[] | null;
      });
    const list: ReviewItem[] | null = await minePromise;
    if (userId !== this.currentUser().id) {
      return false;
    }
    this.myReviews = list;
    this.reviewsLoading = false;
    return true;
  }

  async withdrawReviewRequest(reviewId: number): Promise<void> {
    const userId: number = this.currentUser().id;
    if (userId <= 0) {
      return;
    }
    await getRepository().withdrawReviewRequest(userId, reviewId);
    await this.loadOwnReviews();
  }

  /**
   * 调整优先级入口：优先取后端下发的 permissions.can_set_priority（登录 / auth/me 返回）；
   * 字段缺失（旧会话 / 旧后端）时回退 flags：仅超管（is_super）或主管（is_supervisor）。
   * 处置人接单前精简视图只保留接单按钮，此时隐藏调整入口。
   */
  canSetPriorityNow(): boolean {
    if (this.isAcceptOnlyView()) {
      return false;
    }
    const u: UserInfo = this.currentUser();
    const perms = u.permissions;
    if (perms !== undefined && perms !== null) {
      const flag: boolean | undefined = perms.can_set_priority;
      if (flag !== undefined && flag !== null) {
        return flag === true;
      }
    }
    return isSuper(u) || isSupervisor(u);
  }

  /** 当前生效优先级：后端未返回 priority 时按严重度推导，避免高亮/展示空白 */
  currentPriority(): string {
    const h: Hazard = this.data().hazard;
    return effectivePriority(h.priority, h.severity);
  }

  hasAction(): boolean {
    return hasAnyAction(this.currentUser(), this.data().hazard);
  }

  isOverdueNow(): boolean {
    return isOverdue(this.data().hazard);
  }

  recommendation(): AssignmentRecommendation | null {
    const ai = this.data().ai_result;
    if (ai === null) {
      return null;
    }
    return recommendationOf(ai);
  }

  /** 一键采用建议的派单预填；无建议时回退当前指派/时限 */
  dispatchPrefill(): DispatchPrefill {
    const h = this.data().hazard;
    const rec: AssignmentRecommendation | null = this.recommendation();
    if (rec !== null && rec.assignee_id !== null) {
      return new DispatchPrefill(rec.assignee_id, rec.deadline_hours, rec.department);
    }
    return new DispatchPrefill(h.assignee_id !== null ? h.assignee_id : 0,
      h.deadline_hours > 0 ? h.deadline_hours : 24, h.department !== null ? h.department : '');
  }

  /** 推荐处置人姓名（用于派单弹层展示，可能不在处置人列表中） */
  recommendedAssigneeName(): string {
    const rec: AssignmentRecommendation | null = this.recommendation();
    if (rec === null || rec.assignee_name === null) {
      return '';
    }
    return rec.assignee_name;
  }

  /** 推荐依据文案（采用建议时预填到派单备注） */
  recommendedRemark(): string {
    const rec: AssignmentRecommendation | null = this.recommendation();
    if (rec === null) {
      return '';
    }
    return rec.rationale;
  }

  async loadAgents(): Promise<void> {
    this.agentsLoading = true;
    this.agentsError = '';
    try {
      this.agents = await getRepository().getUsers('agent');
      this.agentsLoading = false;
    } catch (e) {
      const err = e as AppError;
      this.agentsError = err.message;
      this.agentsLoading = false;
    }
  }

  agentDept(assigneeId: number): string {
    for (let i = 0; i < this.agents.length; i++) {
      if (this.agents[i].id === assigneeId) {
        return this.agents[i].dept;
      }
    }
    return '';
  }

  private async afterMutation(ctx: common.UIAbilityContext, hazardId: number, kind: string): Promise<void> {
    this.detail = await getRepository().getDetail(this.currentUser().id, hazardId);
    await this.syncLive(kind);
    WidgetRefresher.refresh(ctx);
  }

  private async syncLive(kind: string): Promise<void> {
    const h = this.data().hazard;
    if (kind === 'accept') {
      await LiveViewBridge.start(h);
    } else if (kind === 'closed') {
      await LiveViewBridge.stop(h);
    } else {
      await LiveViewBridge.update(h);
    }
  }

  async accept(ctx: common.UIAbilityContext, hazardId: number): Promise<void> {
    this.busy = true;
    try {
      await getRepository().accept(this.currentUser().id, hazardId);
      await this.afterMutation(ctx, hazardId, 'accept');
      this.busy = false;
    } catch (e) {
      this.busy = false;
      throw e as AppError;
    }
  }

  async review(ctx: common.UIAbilityContext, hazardId: number, decision: string, remark: string): Promise<void> {
    this.busy = true;
    try {
      await getRepository().review(this.currentUser().id, hazardId, decision, remark);
      await this.afterMutation(ctx, hazardId, decision === 'pass' ? 'closed' : 'reject');
      this.busy = false;
    } catch (e) {
      this.busy = false;
      throw e as AppError;
    }
  }

  async dispatch(ctx: common.UIAbilityContext, hazardId: number, assigneeId: number, department: string,
    hours: number, remark: string): Promise<void> {
    this.busy = true;
    try {
      await getRepository().dispatch(this.currentUser().id, hazardId, assigneeId, department, hours, remark);
      await this.afterMutation(ctx, hazardId, 'dispatch');
      this.busy = false;
    } catch (e) {
      this.busy = false;
      throw e as AppError;
    }
  }

  /** 管理员退回补充（返回原因必填由弹层保证） */
  async returnForSupplement(ctx: common.UIAbilityContext, hazardId: number, reason: string): Promise<void> {
    this.busy = true;
    try {
      await getRepository().returnHazard(this.currentUser().id, hazardId, reason);
      await this.afterMutation(ctx, hazardId, 'return');
      this.busy = false;
    } catch (e) {
      this.busy = false;
      throw e as AppError;
    }
  }

  /** 上报人撤回自己的待派单上报（成功后事件移出活动列表） */
  async withdraw(ctx: common.UIAbilityContext, hazardId: number): Promise<void> {
    this.busy = true;
    try {
      await getRepository().withdrawHazard(this.currentUser().id, hazardId);
      WidgetRefresher.refresh(ctx);
      this.busy = false;
    } catch (e) {
      this.busy = false;
      throw e as AppError;
    }
  }

  /** 调整优先级（仅主管 / 管理员）：成功后刷新详情并同步小组件/实况窗 */
  async setPriority(ctx: common.UIAbilityContext, hazardId: number, priority: string, remark: string): Promise<void> {
    this.busy = true;
    try {
      await getRepository().setPriority(this.currentUser().id, hazardId, priority, remark);
      await this.afterMutation(ctx, hazardId, 'priority');
      this.busy = false;
    } catch (e) {
      this.busy = false;
      throw e as AppError;
    }
  }

  async comment(ctx: common.UIAbilityContext, hazardId: number, content: string): Promise<TimelineEvent> {
    this.busy = true;
    try {
      const ev: TimelineEvent = await getRepository().addComment(this.currentUser().id, hazardId, content);
      await this.afterMutation(ctx, hazardId, 'comment');
      this.busy = false;
      return ev;
    } catch (e) {
      this.busy = false;
      throw e as AppError;
    }
  }
}
