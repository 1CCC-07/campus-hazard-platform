/**
 * 领域模型：与后端 /api/v1 契约一一对应（见 docs/API.md 与 backend/app/schemas.py）
 * 仅数据定义与空值工厂，不含任何网络/UI 依赖。
 */

export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T;
}

/** 账号能力对象（后端登录 / me 计算下发；旧响应可能缺失，权限函数回退 flags） */
export interface UserPermissions {
  can_manage_users?: boolean;
  can_manage_config?: boolean;
  can_view_audit?: boolean;
  can_view_reports?: boolean;
  can_verify?: boolean;
  can_dispatch?: boolean;
  /** 调整事件优先级（主管 / 超管） */
  can_set_priority?: boolean;
  can_review_decide?: boolean;
  can_request_review?: boolean;
  reviewer_active?: boolean;
  review_owner?: string;
  /** 后端下发：不能自审、可撤回事件（旧服务缺失时回退本地口径） */
  can_withdraw?: boolean;
}

export interface UserInfo {
  id: number;
  name: string;
  role: string; // reporter / agent / admin
  dept: string;
  title?: string;
  username?: string;
  is_super?: number;
  is_supervisor?: number;
  is_reviewer?: number;
  org?: string;
  status?: string;
  permissions?: UserPermissions;
}

/** 登录结果：明文 token 仅在登录响应下发一次，服务端只保存哈希 */
export interface LoginResult {
  token: string;
  expires_at: string;
  user: UserInfo;
}

/** 本机会话持久化结构（用户 + 令牌 + 过期时间） */
export interface StoredSession {
  user: UserInfo;
  token: string;
  expiresAt: string;
}

export interface Building {
  id: number;
  name: string;
  map_x: number;
  map_y: number;
  description: string;
}

export interface HazardImage {
  id: number;
  hazard_id: number;
  file_path: string;
  kind: string; // before / after
  created_at: string;
}

export interface Hazard {
  id: number;
  code: string;
  title: string;
  description: string;
  category: string;
  severity: string;
  severity_reason: string;
  /** 事件优先级：urgent / high / normal / low（旧响应可能缺失，按 severity 推导） */
  priority?: string;
  building_id: number;
  building_name: string;
  location_detail: string;
  status: string;
  reporter_id: number;
  reporter_name: string;
  assignee_id: number | null;
  assignee_name: string | null;
  department: string | null;
  deadline_hours: number;
  deadline_at: string;
  report_count: number;
  merged_into_id: number | null;
  ai_mode: string; // llm / fallback
  created_at: string;
  updated_at: string;
  closed_at: string | null;
  overdue?: boolean;
  /** 派生状态：processing 且最近一次 submitted/rejected 事件为 rejected（旧响应缺失按 false） */
  rectify_rejected?: boolean;
  remaining_hours?: number;
  handle_hours?: number;
  images?: HazardImage[];
}

/** AI 决策增强：风险等级评估 */
export interface RiskAssessment {
  score: number; // 0-100
  level: string; // critical / major / general / low
  level_label: string; // 重大 / 较大 / 一般 / 低
  factors: string[];
  impact: string;
  basis: string[];
}

/** 分步处置方案步骤 */
export interface PlanStep {
  order: number;
  action: string;
  owner_role: string; // 上报人 / 处置人 / 管理员 / 专业机构
  eta_hours: number;
  deliverable: string;
}

/** 处置方案 */
export interface ActionPlan {
  steps: PlanStep[];
  accept_points: string[];
}

/** 处置建议四组 */
export interface AdviceGroups {
  immediate: string[];
  protection: string[];
  interim: string[];
  longterm: string[];
}

export interface RecommendationAlt {
  assignee_id: number;
  assignee_name: string;
  load: number;
}

/** 建议分配 */
export interface AssignmentRecommendation {
  department: string;
  assignee_id: number | null;
  assignee_name: string | null;
  deadline_hours: number;
  rule: string;
  rationale: string;
  alternatives: RecommendationAlt[];
}

/** 上报后临时应对策略 */
export interface TempGuide {
  title: string;
  items: string[];
  note: string;
}

export interface AiResult {
  summary: string;
  hazards: string[];
  actions: string[];
  guideline_refs: string[];
  risk?: RiskAssessment;
  plan?: ActionPlan;
  advice?: AdviceGroups;
  recommendation?: AssignmentRecommendation;
  ai_generated?: boolean;
  ai_disclaimer?: string;
  temp_guide?: TempGuide;
}

export interface TimelineEvent {
  id: number;
  hazard_id: number;
  actor_id: number | null;
  actor_name: string;
  action: string;
  content: string;
  payload_json: string | null;
  created_at: string;
}

export interface HazardDetail {
  hazard: Hazard;
  images: HazardImage[];
  timeline: TimelineEvent[];
  ai_result: AiResult | null;
  /** 最近一次被驳回的整改快照（后端派生；旧响应可能缺失） */
  last_rectify?: LastRectify | null;
  /** 历次整改提交历史：最新在最后、之前按时间升序（后端派生；旧响应可能缺失，缺失按空数组处理） */
  rectify_history?: RectifyHistoryItem[];
}

/** 最近一次被驳回的整改快照 */
export interface LastRectify {
  exist: boolean;
  note: string;
  images: HazardImage[];
  reject_reason: string;
  submitted_at: string;
}

/**
 * 一次整改提交的派生快照（审核对比用）。
 * 由后端从时间轴 submitted/rejected/closed 与整改后照片派生，不改表结构；
 * version 从 1 递增，最新版本在数组最后并置 is_current=true。
 */
export interface RectifyHistoryItem {
  /** 第几次整改提交（从 1 递增） */
  version: number;
  submitted_at: string;
  /** 整改说明（可能为空串） */
  note: string;
  /** 该次提交对应的整改后照片 */
  images: HazardImage[];
  /** 该次提交被验收驳回的原因（未被驳回为空串） */
  rejected_reason: string;
  /** 该次提交被验收驳回的时间（未被驳回为 null） */
  rejected_at: string | null;
  /** 该次提交是否已验收通过 */
  accepted: boolean;
  /** 是否为最新（当前）提交 */
  is_current: boolean;
}

/** 「完善建议」：默认规则，可选模型增强 */
export interface GuidanceResult {
  suggestions: string[];
  checklist: string[];
  source: string; // rule / model
  reason: string;
}

/** 本机草稿箱条目（仅客户端，按 userId 隔离） */
export interface LocalDraft {
  id: string;
  description: string;
  buildingName: string;
  location: string;
  photos: UploadDraftFile[];
  reason: string;
  savedAt: string;
  userId: number;
}

export interface DispatchInfo {
  rule_matched: string;
  auto: boolean;
}

export interface CreateHazardResult {
  hazard: Hazard;
  ai_result: AiResult | null;
  dispatch: DispatchInfo;
  duplicate_of: number | null;
}

export interface HazardListData {
  list: Hazard[];
  total: number;
}

export interface NotificationItem {
  id: number;
  user_id: number;
  hazard_id: number;
  type: string;
  content: string;
  is_read: number; // 0 / 1
  created_at: string;
}

export interface UploadDraftFile {
  uri: string;
  name: string;
}

/** 传感器监测事件（仅本机内存） */
export interface SensorEvent {
  id: number;
  type: string;
  title: string;
  categoryHint: string;
  severityHint: string;
  description: string;
  value: number;
  unit: string;
  at: string;
}

/** 传感器规则（集中配置） */
export interface SensorRule {
  type: string;
  sensor: string;
  title: string;
  unit: string;
  threshold: number;
  above: boolean; // true: 大于阈值触发；false: 小于阈值触发
  holdMs: number; // 持续时间要求
  cooldownMs: number; // 冷却时间
  categoryHint: string;
  severityHint: string;
  description: string;
}

/** 上报草稿（结果页跳转 / 深链 / 传感器转上报） */
export interface ReportDraft {
  description: string;
  buildingName: string;
  location: string;
  /** 非空表示「已退回事件重提」：复用同一事件 id */
  resubmitId?: number;
  /** 非空表示草稿箱恢复：成功后清除该草稿 */
  draftId?: string;
}

// ---------------------------------------------------------------------------
// 空值工厂（ArkUI 子组件成员变量需要本地初始值）
// ---------------------------------------------------------------------------
export function emptyUser(): UserInfo {
  return { id: 0, name: '', role: 'reporter', dept: '' };
}

export function emptyLoginResult(): LoginResult {
  return { token: '', expires_at: '', user: emptyUser() };
}

export function emptyStoredSession(): StoredSession {
  return { user: emptyUser(), token: '', expiresAt: '' };
}

export function emptyHazard(): Hazard {
  return {
    id: 0, code: '', title: '', description: '', category: 'other', severity: 'low', severity_reason: '',
    priority: 'normal',
    building_id: 0, building_name: '', location_detail: '', status: 'pending',
    reporter_id: 0, reporter_name: '', assignee_id: null, assignee_name: null, department: null,
    deadline_hours: 24, deadline_at: '', report_count: 1, merged_into_id: null, ai_mode: 'fallback',
    created_at: '', updated_at: '', closed_at: null
  };
}

export function emptyRisk(): RiskAssessment {
  return { score: 0, level: 'low', level_label: '低', factors: [], impact: '', basis: [] };
}

export function emptyPlan(): ActionPlan {
  return { steps: [], accept_points: [] };
}

export function emptyAdvice(): AdviceGroups {
  return { immediate: [], protection: [], interim: [], longterm: [] };
}

export function emptyRecommendation(): AssignmentRecommendation {
  return {
    department: '', assignee_id: null, assignee_name: null, deadline_hours: 24,
    rule: '', rationale: '', alternatives: []
  };
}

export function emptyTempGuide(): TempGuide {
  return { title: '', items: [], note: '' };
}

export function emptyAi(): AiResult {
  return { summary: '', hazards: [], actions: [], guideline_refs: [] };
}

export function emptyTimelineEvent(): TimelineEvent {
  return {
    id: 0, hazard_id: 0, actor_id: null, actor_name: '', action: 'comment', content: '',
    payload_json: null, created_at: ''
  };
}

export function emptyHazardDetail(): HazardDetail {
  return {
    hazard: emptyHazard(), images: [], timeline: [], ai_result: null, last_rectify: null,
    rectify_history: []
  };
}

export function emptyLastRectify(): LastRectify {
  return { exist: false, note: '', images: [], reject_reason: '', submitted_at: '' };
}

export function emptyRectifyHistoryItem(): RectifyHistoryItem {
  return {
    version: 0, submitted_at: '', note: '', images: [], rejected_reason: '', rejected_at: null,
    accepted: false, is_current: false
  };
}

export function emptyGuidanceResult(): GuidanceResult {
  return { suggestions: [], checklist: [], source: 'rule', reason: '' };
}

export function emptyLocalDraft(): LocalDraft {
  return {
    id: '', description: '', buildingName: '', location: '', photos: [], reason: '', savedAt: '', userId: 0
  };
}

/** 详情的安全视图：last_rectify 缺失时返回空快照 */
export function lastRectifyOf(detail: HazardDetail): LastRectify {
  const lr: LastRectify | null | undefined = detail.last_rectify;
  return lr !== undefined && lr !== null ? lr : emptyLastRectify();
}

/** 详情的安全视图：rectify_history 缺失（旧后端响应）时返回空数组，避免渲染崩溃 */
export function rectifyHistoryOf(detail: HazardDetail): RectifyHistoryItem[] {
  const list: RectifyHistoryItem[] | null | undefined = detail.rectify_history;
  if (list === undefined || list === null) {
    return [];
  }
  return list;
}

export function emptyCreateResult(): CreateHazardResult {
  return { hazard: emptyHazard(), ai_result: null, dispatch: { rule_matched: '', auto: true }, duplicate_of: null };
}

export function emptyReportDraft(): ReportDraft {
  return { description: '', buildingName: '', location: '' };
}

/** AI 结果的安全视图：缺字段时返回空对象，避免渲染崩溃 */
export function riskOf(ai: AiResult): RiskAssessment {
  return ai.risk !== undefined && ai.risk !== null ? ai.risk : emptyRisk();
}

export function planOf(ai: AiResult): ActionPlan {
  return ai.plan !== undefined && ai.plan !== null ? ai.plan : emptyPlan();
}

export function adviceOf(ai: AiResult): AdviceGroups {
  return ai.advice !== undefined && ai.advice !== null ? ai.advice : emptyAdvice();
}

export function recommendationOf(ai: AiResult): AssignmentRecommendation {
  return ai.recommendation !== undefined && ai.recommendation !== null ? ai.recommendation : emptyRecommendation();
}

export function tempGuideOf(ai: AiResult): TempGuide {
  return ai.temp_guide !== undefined && ai.temp_guide !== null ? ai.temp_guide : emptyTempGuide();
}

// ---------------------------------------------------------------------------
// 管理端模型（账号 / 阈值 / 提供方 / 审计 / 复核 / 报表）
// ---------------------------------------------------------------------------
export interface AdminUser {
  id: number;
  name: string;
  role: string;
  dept: string;
  title: string;
  username: string;
  is_super: number;
  is_supervisor: number;
  is_reviewer: number;
  org: string;
  status: string;
}

export interface ProviderItem {
  id: string;
  name: string;
  kind: string;
  base_url: string;
  model: string;
  enabled: boolean;
  is_builtin: boolean;
  has_key: boolean;
  api_key?: string;
}

export interface ProvidersData {
  providers: ProviderItem[];
  active: string;
}

export interface AuditEntry {
  id: number;
  actor_id: number;
  actor_name: string;
  action: string;
  target_type: string;
  target_id: number;
  created_at: string;
}

export interface ReviewItem {
  id: number;
  hazard_id: number;
  requested_by?: number;
  requester_name: string;
  reason: string;
  status: string;
  decided_by?: number | null;
  decider_name: string;
  decision_note: string;
  created_at: string;
  decided_at?: string | null;
  hazard_code: string;
  hazard_title: string;
  hazard_status: string;
  hazard_reporter_id?: number;
}

export interface SafetyReport {
  days: number;
  total: number;
  closed: number;
  avg_handle_hours: number;
  on_time_rate: number;
  overdue_now: number;
  summary: string;
  ai_generated: boolean;
  suggestions: string[];
  top_categories: TopCategory[];
  top_buildings: TopBuilding[];
}

export interface TopCategory {
  category: string;
  label: string;
  count: number;
}

export interface TopBuilding {
  building: string;
  count: number;
}

export interface RiskAlert {
  level: string; // high / medium / low
  kind: string;
  title: string;
  detail: string;
  suggestion: string;
  count: number;
  hazard_ids: number[];
}

export interface RiskPushResult {
  notified: number;
  recipients: number;
  alerts: number;
}

export interface RiskAlertData {
  generated_at: string;
  total: number;
  alerts: RiskAlert[];
}

// ---------------------------------------------------------------------------
// 三端统一 AI 助手（字段与后端 schemas/assistant.py 扁平契约一致）
// ---------------------------------------------------------------------------
/** 单条会话消息（仅当前会话，不落库） */
export interface AssistantMessage {
  role: string; // user / assistant
  text: string;
}

/** 助手动作提议（未确认不得执行） */
export interface AssistantAction {
  type: string; // create_report / dispatch
  summary: string;
  hazard_id: number;
  hazard_code: string;
  assignee_id: number;
  assignee_name: string;
  department: string;
  deadline_hours: number;
  remark: string;
  description: string;
  building_id: number;
  building_name: string;
  location_detail: string;
}

/** 问答响应数据 */
export interface AssistantChatData {
  reply: string;
  model_used: string; // llm / rule
  degraded: boolean;
  action: AssistantAction | null;
}

/** 写操作执行结果 */
export interface AssistantExecuteData {
  type: string;
  message: string;
  hazard: Hazard | null;
}

export function emptyAssistantMessage(): AssistantMessage {
  return { role: 'user', text: '' };
}

export function emptyAssistantAction(): AssistantAction {
  return {
    type: '', summary: '', hazard_id: 0, hazard_code: '', assignee_id: 0, assignee_name: '',
    department: '', deadline_hours: 0, remark: '', description: '', building_id: 0, building_name: '',
    location_detail: ''
  };
}

export function emptyAssistantChatData(): AssistantChatData {
  return { reply: '', model_used: 'rule', degraded: true, action: null };
}

export function emptyAssistantExecuteData(): AssistantExecuteData {
  return { type: '', message: '', hazard: null };
}

/** 阈值配置（数值型，键与后端一致） */
export class ThresholdsConfig {
  duplicate_window_hours: number = 72;
  duplicate_text_threshold: number = 0.42;
  duplicate_text_threshold_same: number = 0.28;
  high_severity_deadline_hours: number = 2;
  medium_severity_deadline_hours: number = 8;
  low_severity_deadline_hours: number = 24;
  overdue_warn_hours: number = 0;
  frequent_event_count: number = 3;
  frequent_event_window_days: number = 7;
  sensor_cooldown_minutes: number = 5;
  report_max_len: number = 200;
}

export function emptyAdminUser(): AdminUser {
  return {
    id: 0, name: '', role: 'reporter', dept: '', title: '', username: '',
    is_super: 0, is_supervisor: 0, is_reviewer: 0, org: '', status: 'active'
  };
}
