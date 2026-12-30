/**
 * 管理端 API 封装：直连 /api/v1/admin/* 与复核端点，复用 HttpClient 信封与 Bearer 令牌。
 * 仅主管/复核/超管可调用（后端二次校验），失败抛 AppError。
 */
import { http } from '@kit.NetworkKit';
import {
  AdminUser, AuditEntry, ProvidersData, ProviderItem, ReviewItem, RiskAlertData, RiskPushResult, SafetyReport,
  ThresholdsConfig
} from '../domain/models';
import { rawRequest } from './HttpClient';

interface CreateUserBody {
  name: string;
  role: string;
  dept: string;
  title: string;
  username: string;
  password: string;
  is_super: boolean;
  is_supervisor: boolean;
  is_reviewer: boolean;
}

interface UpdateUserBody {
  name?: string;
  status?: string;
  title?: string;
  dept?: string;
  is_super?: boolean;
  is_supervisor?: boolean;
  is_reviewer?: boolean;
  password?: string;
}

interface DecideBody {
  decider_id: number;
  approve: boolean;
  note: string;
}

interface ReviewRequestBody {
  requester_id: number;
  reason: string;
}

interface ThresholdsBody {
  values: ThresholdsConfig;
}

interface ProvidersBody {
  providers: ProviderItem[];
  active: string;
}

export class AdminApi {
  static listUsers(op: number): Promise<AdminUser[]> {
    return rawRequest<AdminUser[]>(http.RequestMethod.GET, '/admin/users');
  }

  static createUser(op: number, body: CreateUserBody): Promise<AdminUser> {
    return rawRequest<AdminUser>(http.RequestMethod.POST, '/admin/users', JSON.stringify(body));
  }

  static updateUser(op: number, id: number, body: Record<string, Object>): Promise<AdminUser> {
    return rawRequest<AdminUser>(http.RequestMethod.PATCH, '/admin/users/' + id.toString(), JSON.stringify(body));
  }

  static deleteUser(op: number, id: number): Promise<void> {
    return rawRequest<void>(http.RequestMethod.DELETE, '/admin/users/' + id.toString());
  }

  static getThresholds(op: number): Promise<ThresholdsConfig> {
    return rawRequest<ThresholdsConfig>(http.RequestMethod.GET, '/admin/config/thresholds');
  }

  static saveThresholds(op: number, values: ThresholdsConfig): Promise<ThresholdsConfig> {
    const body: ThresholdsBody = { values: values };
    return rawRequest<ThresholdsConfig>(http.RequestMethod.PUT, '/admin/config/thresholds', JSON.stringify(body));
  }

  static getProviders(op: number): Promise<ProvidersData> {
    return rawRequest<ProvidersData>(http.RequestMethod.GET, '/admin/providers');
  }

  static saveProviders(op: number, providers: ProviderItem[], active: string): Promise<ProvidersData> {
    const body: ProvidersBody = { providers: providers, active: active };
    return rawRequest<ProvidersData>(http.RequestMethod.PUT, '/admin/providers', JSON.stringify(body));
  }

  static getAudit(op: number, limit: number): Promise<AuditEntry[]> {
    return rawRequest<AuditEntry[]>(http.RequestMethod.GET, '/admin/audit?limit=' + limit.toString());
  }

  static listReviews(op: number, status: string): Promise<ReviewItem[]> {
    const q: string = status.length > 0 ? '?status=' + status : '';
    return rawRequest<ReviewItem[]>(http.RequestMethod.GET, '/admin/reviews' + q);
  }

  static decideReview(op: number, id: number, approve: boolean, note: string): Promise<ReviewItem> {
    const body: DecideBody = { decider_id: op, approve: approve, note: note };
    return rawRequest<ReviewItem>(http.RequestMethod.POST, '/admin/reviews/' + id.toString() + '/decide',
      JSON.stringify(body));
  }

  static getReport(op: number, days: number): Promise<SafetyReport> {
    return rawRequest<SafetyReport>(http.RequestMethod.GET, '/admin/reports/safety?days=' + days.toString());
  }

  static requestReview(requesterId: number, hazardId: number, reason: string): Promise<ReviewItem> {
    const body: ReviewRequestBody = { requester_id: requesterId, reason: reason };
    return rawRequest<ReviewItem>(http.RequestMethod.POST, '/hazards/' + hazardId.toString() + '/review-request',
      JSON.stringify(body));
  }

  /** 本人提交的复核申请（含 pending/approved/rejected/withdrawn 历史） */
  static myReviews(operatorId: number): Promise<ReviewItem[]> {
    return rawRequest<ReviewItem[]>(http.RequestMethod.GET, '/reviews/mine');
  }

  /** 撤回本人待处理复核申请：无请求体，仅申请人本人可撤 */
  static withdrawReview(operatorId: number, reviewId: number): Promise<ReviewItem> {
    return rawRequest<ReviewItem>(http.RequestMethod.POST, '/reviews/' + reviewId.toString() + '/withdraw');
  }

  static riskAlerts(op: number): Promise<RiskAlertData> {
    return rawRequest<RiskAlertData>(http.RequestMethod.GET, '/risk-alerts');
  }

  static riskAlertsNotify(op: number): Promise<RiskPushResult> {
    return rawRequest<RiskPushResult>(http.RequestMethod.POST, '/risk-alerts/notify', '{}');
  }
}
