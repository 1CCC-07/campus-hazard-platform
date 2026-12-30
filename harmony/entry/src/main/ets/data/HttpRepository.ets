/**
 * HTTP Repository：映射 /api/v1 接口，复用 HttpClient 的 Bearer 令牌/信封/multipart 能力。
 * 身份由服务端从令牌解析；请求体中的操作人字段仍需与登录用户一致。
 */
import { common } from '@kit.AbilityKit';
import { http } from '@kit.NetworkKit';
import { Config } from '../common/Config';
import {
  AssistantAction, AssistantChatData, AssistantExecuteData, AssistantMessage, Building, CreateHazardResult,
  GuidanceResult, Hazard, HazardDetail, HazardListData, LoginResult, NotificationItem, ReviewItem, TimelineEvent,
  UploadDraftFile, UserInfo
} from '../domain/models';
import { AppError } from '../domain/errors';
import {
  CreateHazardDraft, HazardQuery, HazardRepository, mergeRelatedHazardIds, timelineMergedChildIds
} from './HazardRepository';
import { getAuthToken, MultipartField, postMultipart, rawRequest, setAuthToken } from './HttpClient';
import { AdminApi } from './AdminApi';

interface AcceptBody {
  operator_id: number;
}

interface ReviewBody {
  operator_id: number;
  decision: string;
  remark: string;
}

interface PriorityBody {
  operator_id: number;
  priority: string;
  remark: string;
}

interface CommentBody {
  actor_id: number;
  content: string;
}

interface DispatchBody {
  operator_id: number;
  assignee_id: number;
  department: string;
  deadline_hours: number;
  remark: string;
}

interface ReturnBody {
  operator_id: number;
  reason: string;
}

interface WithdrawBody {
  operator_id: number;
}

interface GuidanceBody {
  operation: string;
  use_model: boolean;
}

interface AssistantChatBody {
  user_id: number;
  message: string;
  history: AssistantMessage[];
}

interface AssistantExecuteBody {
  user_id: number;
  type: string;
  request_id: string;
  description: string;
  building_id: number;
  location_detail: string;
  hazard_id: number;
  assignee_id: number;
  department: string;
  deadline_hours: number;
  remark: string;
}

export class HttpRepository extends HazardRepository {
  private snapshot: Hazard[] = [];

  getUsers(role: string): Promise<UserInfo[]> {
    const query: string = role.length > 0 ? '?role=' + role : '';
    return rawRequest<UserInfo[]>(http.RequestMethod.GET, '/users' + query);
  }

  login(username: string, password: string): Promise<LoginResult> {
    const body: string = JSON.stringify({ 'username': username, 'password': password } as Record<string, string>);
    return rawRequest<LoginResult>(http.RequestMethod.POST, '/auth/login', body, true)
      .then((result: LoginResult) => {
        setAuthToken(result.token);
        return result;
      });
  }

  logout(): Promise<void> {
    // 退出后服务端吊销当前令牌；即使令牌已失效也不触发 401 统一回登录页回调
    return rawRequest<void>(http.RequestMethod.POST, '/auth/logout', undefined, false, true);
  }

  me(): Promise<UserInfo> {
    return rawRequest<UserInfo>(http.RequestMethod.GET, '/auth/me');
  }

  getBuildings(): Promise<Building[]> {
    return rawRequest<Building[]>(http.RequestMethod.GET, '/buildings');
  }

  listHazards(query: HazardQuery): Promise<HazardListData> {
    let q: string = '?page=1&size=' + Config.PAGE_SIZE.toString();
    if (query.reporterId > 0) {
      q = q + '&reporter_id=' + query.reporterId.toString();
    }
    if (query.assigneeId > 0) {
      q = q + '&assignee_id=' + query.assigneeId.toString();
    }
    if (query.includeMerged) {
      q = q + '&include_merged=true';
    }
    return rawRequest<HazardListData>(http.RequestMethod.GET, '/hazards' + q)
      .then((data: HazardListData) => {
        this.snapshot = data.list;
        return data;
      });
  }

  getDetail(operatorId: number, hazardId: number): Promise<HazardDetail> {
    // 响应中的 last_rectify 与 HazardDetail 接口声明一致，直接透传（旧后端缺失时为 undefined）
    return rawRequest<HazardDetail>(http.RequestMethod.GET, '/hazards/' + hazardId.toString());
  }

  createHazard(context: common.UIAbilityContext, reporterId: number,
    draft: CreateHazardDraft): Promise<CreateHazardResult> {
    const fields: MultipartField[] = [
      { name: 'description', value: draft.description },
      { name: 'building_id', value: draft.buildingId.toString() },
      { name: 'location_detail', value: draft.locationDetail },
      { name: 'reporter_id', value: reporterId.toString() }
    ];
    return postMultipart<CreateHazardResult>('/hazards', fields, draft.images, 'images');
  }

  accept(operatorId: number, hazardId: number): Promise<Hazard> {
    const body: AcceptBody = { operator_id: operatorId };
    return rawRequest<Hazard>(http.RequestMethod.POST, '/hazards/' + hazardId.toString() + '/accept',
      JSON.stringify(body));
  }

  submitRectify(context: common.UIAbilityContext, operatorId: number, hazardId: number,
    note: string, images: UploadDraftFile[]): Promise<Hazard> {
    const fields: MultipartField[] = [
      { name: 'note', value: note },
      { name: 'operator_id', value: operatorId.toString() }
    ];
    return postMultipart<Hazard>('/hazards/' + hazardId.toString() + '/submit', fields,
      images, 'after_images');
  }

  review(operatorId: number, hazardId: number, decision: string, remark: string): Promise<Hazard> {
    const body: ReviewBody = { operator_id: operatorId, decision: decision, remark: remark };
    return rawRequest<Hazard>(http.RequestMethod.POST, '/hazards/' + hazardId.toString() + '/review',
      JSON.stringify(body));
  }

  setPriority(operatorId: number, hazardId: number, priority: string, remark: string): Promise<Hazard> {
    const body: PriorityBody = { operator_id: operatorId, priority: priority, remark: remark };
    return rawRequest<Hazard>(http.RequestMethod.PATCH, '/hazards/' + hazardId.toString() + '/priority',
      JSON.stringify(body)).then((hazard: Hazard) => {
      // 同步最近列表快照，避免助手/派生计算读到旧优先级
      for (let i = 0; i < this.snapshot.length; i++) {
        if (this.snapshot[i].id === hazard.id) {
          this.snapshot[i] = hazard;
        }
      }
      return hazard;
    });
  }

  dispatch(operatorId: number, hazardId: number, assigneeId: number, department: string,
    deadlineHours: number, remark: string): Promise<Hazard> {
    const body: DispatchBody = {
      operator_id: operatorId, assignee_id: assigneeId, department: department,
      deadline_hours: deadlineHours, remark: remark
    };
    return rawRequest<Hazard>(http.RequestMethod.POST, '/hazards/' + hazardId.toString() + '/dispatch',
      JSON.stringify(body));
  }

  addComment(actorId: number, hazardId: number, content: string): Promise<TimelineEvent> {
    const body: CommentBody = { actor_id: actorId, content: content };
    return rawRequest<TimelineEvent>(http.RequestMethod.POST, '/hazards/' + hazardId.toString() + '/comments',
      JSON.stringify(body));
  }

  returnHazard(operatorId: number, hazardId: number, reason: string): Promise<Hazard> {
    const body: ReturnBody = { operator_id: operatorId, reason: reason };
    return rawRequest<Hazard>(http.RequestMethod.POST, '/hazards/' + hazardId.toString() + '/return',
      JSON.stringify(body));
  }

  withdrawHazard(operatorId: number, hazardId: number): Promise<Hazard> {
    const body: WithdrawBody = { operator_id: operatorId };
    return rawRequest<Hazard>(http.RequestMethod.POST, '/hazards/' + hazardId.toString() + '/withdraw',
      JSON.stringify(body)).catch((err: Error) => {
      // 旧服务只允许 pending 撤回；新版才对已派单/已退回放行。
      if (err instanceof AppError && err.code === 40907 &&
        (err.message.indexOf('已派单') >= 0 || err.message.indexOf('已退回') >= 0)) {
        throw new AppError('当前备份服务暂不支持该状态撤回，请升级后端后重试', 40907);
      }
      throw err;
    });
  }

  resubmitHazard(context: common.UIAbilityContext, reporterId: number, hazardId: number,
    draft: CreateHazardDraft): Promise<CreateHazardResult> {
    const fields: MultipartField[] = [
      { name: 'description', value: draft.description },
      { name: 'building_id', value: draft.buildingId.toString() },
      { name: 'location_detail', value: draft.locationDetail },
      { name: 'reporter_id', value: reporterId.toString() }
    ];
    return postMultipart<CreateHazardResult>('/hazards/' + hazardId.toString() + '/resubmit',
      fields, draft.images, 'images');
  }

  requestReview(requesterId: number, hazardId: number, reason: string): Promise<ReviewItem> {
    return AdminApi.requestReview(requesterId, hazardId, reason);
  }

  myReviewRequests(userId: number): Promise<ReviewItem[]> {
    return AdminApi.myReviews(userId);
  }

  withdrawReviewRequest(userId: number, reviewId: number): Promise<ReviewItem> {
    return AdminApi.withdrawReview(userId, reviewId);
  }

  refineGuidance(operatorId: number, hazardId: number, operation: string,
    useModel: boolean): Promise<GuidanceResult> {
    const body: GuidanceBody = { operation: operation, use_model: useModel };
    return rawRequest<GuidanceResult>(http.RequestMethod.POST,
      '/hazards/' + hazardId.toString() + '/guidance', JSON.stringify(body));
  }

  assistantChat(userId: number, message: string,
    history: AssistantMessage[]): Promise<AssistantChatData> {
    const body: AssistantChatBody = { user_id: userId, message: message, history: history };
    return rawRequest<AssistantChatData>(http.RequestMethod.POST, '/assistant/chat', JSON.stringify(body));
  }

  assistantExecute(userId: number, actionType: string, requestId: string,
    action: AssistantAction): Promise<AssistantExecuteData> {
    const body: AssistantExecuteBody = {
      user_id: userId, type: actionType, request_id: requestId,
      description: action.description, building_id: action.building_id, location_detail: action.location_detail,
      hazard_id: action.hazard_id, assignee_id: action.assignee_id, department: action.department,
      deadline_hours: action.deadline_hours, remark: action.remark
    };
    return rawRequest<AssistantExecuteData>(http.RequestMethod.POST, '/assistant/execute', JSON.stringify(body));
  }

  getNotifications(userId: number): Promise<NotificationItem[]> {
    return rawRequest<NotificationItem[]>(http.RequestMethod.GET, '/notifications?user_id=' + userId.toString());
  }

  readNotification(userId: number, notificationId: number): Promise<void> {
    return rawRequest<void>(http.RequestMethod.POST,
      '/notifications/' + notificationId.toString() + '/read');
  }

  readHazardNotifications(userId: number, hazardId: number, detail: HazardDetail): Promise<number> {
    const token: string = getAuthToken();
    return rawRequest<number>(http.RequestMethod.POST,
      '/notifications/hazard/' + hazardId.toString() + '/read').then((count: number) => {
      // 契约固定返回 int；对异常非数值响应不做乐观推断，避免界面误报已读。
      if (typeof count !== 'number' || !Number.isInteger(count) || count < 0) {
        throw new AppError('返回格式异常', 50001);
      }
      return count;
    }).catch((err: Error) => {
      // 旧服务端无该路由：未挂载静态根为 40400，挂载 / 后 StaticFiles 返回 40500。
      // 仅这两种通用路由错误回退；业务错误（403/40404/5xx 等）保持失败。
      if (err instanceof AppError &&
        (err.code === 40400 || err.code === 40500 || err.code === 404 || err.code === 405)) {
        if (getAuthToken() !== token) {
          throw new AppError('登录状态已变更', 40110);
        }
        return this.readNotificationsOneByOne(userId, hazardId, detail, token);
      }
      throw err;
    });
  }

  private ensureSameToken(token: string): void {
    if (getAuthToken() !== token) {
      throw new AppError('登录状态已变更', 40110);
    }
  }

  /**
   * 旧后端回退：仅重取本人通知列表，再逐条调用已有的单条已读接口。
   * 用已加载详情时间轴中 action==='merged' 的 merged_hazard_id 补全合并子事件；
   * 每次写前确认仍是同一登录令牌，无法确认归属的通知不置已读。
   */
  private async readNotificationsOneByOne(userId: number, hazardId: number, detail: HazardDetail,
    token: string): Promise<number> {
    this.ensureSameToken(token);
    const items: NotificationItem[] = await this.getNotifications(userId);
    this.ensureSameToken(token);
    let hasUnread: boolean = false;
    for (let i = 0; i < items.length; i++) {
      if (items[i].user_id === userId && items[i].is_read === 0) {
        hasUnread = true;
        break;
      }
    }
    if (!hasUnread) {
      return 0;
    }
    const targets: number[] = mergeRelatedHazardIds(hazardId, timelineMergedChildIds(detail));
    let count: number = 0;
    for (let i = 0; i < items.length; i++) {
      const item: NotificationItem = items[i];
      if (item.user_id === userId && item.is_read === 0 && targets.indexOf(item.hazard_id) >= 0) {
        this.ensureSameToken(token);
        await this.readNotification(userId, item.id);
        this.ensureSameToken(token);
        count++;
      }
    }
    return count;
  }

  getHazardSnapshot(): Hazard[] {
    return this.snapshot.slice();
  }
}
