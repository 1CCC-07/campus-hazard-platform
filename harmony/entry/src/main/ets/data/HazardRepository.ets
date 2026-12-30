/**
 * Repository 抽象接口：页面唯一数据依赖。Mock 与 HTTP 两套实现共用此契约。
 * 失败统一抛出 domain/errors.AppError{code,message}。
 */
import { common } from '@kit.AbilityKit';
import {
  AssistantAction, AssistantChatData, AssistantExecuteData, AssistantMessage, Building, CreateHazardResult,
  GuidanceResult, Hazard, HazardDetail, HazardListData, LoginResult, NotificationItem, ReviewItem, TimelineEvent,
  UploadDraftFile, UserInfo
} from '../domain/models';

/** 合并目标去重：主事件在前，随后为已确认合并到它的子事件（不含已读/归属判定） */
export function mergeRelatedHazardIds(hazardId: number, mergedIds: number[]): number[] {
  const ids: number[] = [hazardId];
  for (let i = 0; i < mergedIds.length; i++) {
    if (mergedIds[i] > 0 && ids.indexOf(mergedIds[i]) < 0) {
      ids.push(mergedIds[i]);
    }
  }
  return ids;
}

interface TimelinePayload {
  merged_hazard_id?: number;
}

/** 详情时间轴里 action==='merged' 且写明 merged_hazard_id 的记录，可确认是该主事件下的合并子事件 */
export function timelineMergedChildIds(detail: HazardDetail): number[] {
  const ids: number[] = [];
  for (let i = 0; i < detail.timeline.length; i++) {
    if (detail.timeline[i].action !== 'merged') {
      continue;
    }
    const raw: string | null = detail.timeline[i].payload_json;
    if (raw === null || raw.length === 0) {
      continue;
    }
    try {
      const payload = JSON.parse(raw) as TimelinePayload;
      const value: number | undefined = payload.merged_hazard_id;
      if (value !== undefined && Number.isInteger(value) && value > 0) {
        if (ids.indexOf(value) < 0) {
          ids.push(value);
        }
      }
    } catch (e) {
      // 单条时间轴 payload 损坏不影响其余已读判定
    }
  }
  return ids;
}

/** 列表查询参数 */
export class HazardQuery {
  operatorId: number;
  reporterId: number;
  assigneeId: number;
  includeMerged: boolean;

  constructor(operatorId: number, reporterId: number, assigneeId: number, includeMerged: boolean) {
    this.operatorId = operatorId;
    this.reporterId = reporterId;
    this.assigneeId = assigneeId;
    this.includeMerged = includeMerged;
  }
}

/** 上报草稿（提交给 Repository 的入参） */
export class CreateHazardDraft {
  description: string;
  buildingId: number;
  locationDetail: string;
  images: UploadDraftFile[];

  constructor(description: string, buildingId: number, locationDetail: string, images: UploadDraftFile[]) {
    this.description = description;
    this.buildingId = buildingId;
    this.locationDetail = locationDetail;
    this.images = images;
  }
}

export abstract class HazardRepository {
  abstract getUsers(role: string): Promise<UserInfo[]>;

  /** 账号密码登录：成功返回 token / expires_at / user，失败抛 AppError */
  abstract login(username: string, password: string): Promise<LoginResult>;

  /** 退出登录：通知服务端吊销当前令牌 */
  abstract logout(): Promise<void>;

  /** 当前登录用户（校验本机保存的会话是否仍有效） */
  abstract me(): Promise<UserInfo>;

  abstract getBuildings(): Promise<Building[]>;

  abstract listHazards(query: HazardQuery): Promise<HazardListData>;

  abstract getDetail(operatorId: number, hazardId: number): Promise<HazardDetail>;

  abstract createHazard(context: common.UIAbilityContext, reporterId: number,
    draft: CreateHazardDraft): Promise<CreateHazardResult>;

  abstract accept(operatorId: number, hazardId: number): Promise<Hazard>;

  abstract submitRectify(context: common.UIAbilityContext, operatorId: number, hazardId: number,
    note: string, images: UploadDraftFile[]): Promise<Hazard>;

  abstract review(operatorId: number, hazardId: number, decision: string, remark: string): Promise<Hazard>;

  /** 调整事件优先级（仅主管/管理员）：返回更新后的事件 */
  abstract setPriority(operatorId: number, hazardId: number, priority: string, remark: string): Promise<Hazard>;

  abstract dispatch(operatorId: number, hazardId: number, assigneeId: number, department: string,
    deadlineHours: number, remark: string): Promise<Hazard>;

  abstract addComment(actorId: number, hazardId: number, content: string): Promise<TimelineEvent>;

  /** 管理员退回补充（原因必填） */
  abstract returnHazard(operatorId: number, hazardId: number, reason: string): Promise<Hazard>;

  /** 上报人撤回自己的待派单上报 */
  abstract withdrawHazard(operatorId: number, hazardId: number): Promise<Hazard>;

  /** 上报人重提「已退回」事件（复用同一事件 id） */
  abstract resubmitHazard(context: common.UIAbilityContext, reporterId: number, hazardId: number,
    draft: CreateHazardDraft): Promise<CreateHazardResult>;

  /** 提交人工复核申请（返回新申请；旧服务不支持时抛 AppError） */
  abstract requestReview(requesterId: number, hazardId: number, reason: string): Promise<ReviewItem>;

  /** 本人提交的复核申请列表（旧服务不支持时抛 404 类 AppError） */
  abstract myReviewRequests(userId: number): Promise<ReviewItem[]>;

  /** 撤回本人待处理复核申请（仅 pending，本人） */
  abstract withdrawReviewRequest(userId: number, reviewId: number): Promise<ReviewItem>;

  /** 完善建议：默认规则；useModel=true 走模型增强，失败回退规则 */
  abstract refineGuidance(operatorId: number, hazardId: number, operation: string,
    useModel: boolean): Promise<GuidanceResult>;

  /** 三端统一 AI 助手：自然语言问答（携带当前会话历史；返回可选的待确认动作提议） */
  abstract assistantChat(userId: number, message: string,
    history: AssistantMessage[]): Promise<AssistantChatData>;

  /** 三端统一 AI 助手：确认后执行受限写操作（requestId 作为幂等键） */
  abstract assistantExecute(userId: number, actionType: string, requestId: string,
    action: AssistantAction): Promise<AssistantExecuteData>;

  abstract getNotifications(userId: number): Promise<NotificationItem[]>;

  abstract readNotification(userId: number, notificationId: number): Promise<void>;

  /**
   * 事件详情成功展示后，批量置本人与该事件（含已合并到它的本人子事件）相关的未读通知为已读。
   * 返回本次实际置为已读的条数；不相关、非本人或已读通知不变。
   */
  abstract readHazardNotifications(userId: number, hazardId: number, detail: HazardDetail): Promise<number>;

  /** 最近一次查询的隐患快照（供建议分配计算负载使用；Mock 直接返回内存，HTTP 返回最近列表） */
  abstract getHazardSnapshot(): Hazard[];
}
