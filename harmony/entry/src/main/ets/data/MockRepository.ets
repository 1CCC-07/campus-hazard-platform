/**
 * Mock Repository：内存演示实现，不替代服务端鉴权与校验。
 * 覆盖：查询 / 上报（研判→去重→派单）/ 接单 / 整改 / 验收 / 派单 / 评论 / 消息。
 * 上报与详情均产出 AI 决策增强字段（risk / plan / advice / recommendation / temp_guide）。
 */
import { common } from '@kit.AbilityKit';
import {
  AiResult, AssistantAction, AssistantChatData, AssistantExecuteData, AssistantMessage, Building,
  CreateHazardResult, GuidanceResult, Hazard, HazardDetail, HazardImage, HazardListData,
  LastRectify, LoginResult, NotificationItem, ReviewItem, TimelineEvent, UploadDraftFile, UserInfo
} from '../domain/models';
import { AppError } from '../domain/errors';
import {
  categoryLabel, effectivePriority, PRIORITY_KEYS, priorityForSeverity, priorityLabel, severityLabel, statusLabel
} from '../domain/dictionary';
import { buildGuidance } from '../domain/guidance';
import { matchRule, DispatchRule } from '../domain/dispatchRules';
import {
  checkComment, checkDescription, checkDispatchHours, checkImageCount, checkLocation, checkNote
} from '../domain/validation';
import { CreateHazardDraft, HazardQuery, HazardRepository } from './HazardRepository';
import { canReview, canReturn, canWithdraw, isManager, isSuper, withdrawBlockReason } from '../domain/status';
import { mockStore, isoAfter } from './MockSeed';
import { analyzeMock, buildAiFull, categoryLabelText, findDuplicate, mockTitle, severityLabelText } from './MockAi';

function findHazard(id: number): Hazard {
  for (let i = 0; i < mockStore.hazards.length; i++) {
    if (mockStore.hazards[i].id === id) {
      return mockStore.hazards[i];
    }
  }
  throw new AppError('事件不存在或已被删除', 40402);
}

function findUser(id: number): UserInfo {
  for (let i = 0; i < mockStore.users.length; i++) {
    if (mockStore.users[i].id === id) {
      return mockStore.users[i];
    }
  }
  throw new AppError('用户不存在', 40401);
}

// ---------------------------------------------------------------------------
// 三端统一 AI 助手 Mock 辅助（规则对齐后端 services/assistant.py）
// ---------------------------------------------------------------------------
class MockAssistantParseResult {
  reply: string;
  action: AssistantAction | null;

  constructor(reply: string, action: AssistantAction | null) {
    this.reply = reply;
    this.action = action;
  }
}

function mockFindUser(userId: number): UserInfo | null {
  for (let i = 0; i < mockStore.users.length; i++) {
    if (mockStore.users[i].id === userId) {
      return mockStore.users[i];
    }
  }
  return null;
}

function mockContainsAny(text: string, words: string[]): boolean {
  for (let i = 0; i < words.length; i++) {
    if (words[i].length > 0 && text.indexOf(words[i]) >= 0) {
      return true;
    }
  }
  return false;
}

function mockVisibleHazards(user: UserInfo): Hazard[] {
  const out: Hazard[] = [];
  for (let i = 0; i < mockStore.hazards.length; i++) {
    const h: Hazard = mockStore.hazards[i];
    if (h.status === 'merged' || h.status === 'withdrawn') {
      continue;
    }
    if (user.role === 'agent') {
      if (h.assignee_id !== user.id || h.status === 'returned') {
        continue;
      }
    } else if (user.role === 'reporter') {
      if (h.reporter_id !== user.id) {
        continue;
      }
    } else if (h.status === 'returned') {
      continue;
    }
    out.push(h);
  }
  return out;
}

function mockMatchBuilding(text: string): Building | null {
  let best: Building | null = null;
  for (let i = 0; i < mockStore.buildings.length; i++) {
    const b: Building = mockStore.buildings[i];
    if (b.name.length >= 2 && text.indexOf(b.name) >= 0) {
      if (best === null || b.name.length > best.name.length) {
        best = b;
      }
    }
  }
  return best;
}

function mockIsOverdue(h: Hazard): boolean {
  if (h.overdue === true) {
    return true;
  }
  if (h.remaining_hours !== undefined && h.remaining_hours < 0 &&
    h.status !== 'closed' && h.status !== 'merged' && h.status !== 'withdrawn') {
    return true;
  }
  return false;
}

function mockHasFilterHint(text: string): boolean {
  if (mockContainsAny(text, ['待派单', '待处理', '未派单', '待分配', '已派单', '处理中', '处置中',
    '正在处理', '待验收', '待复核', '待审核', '已归档', '归档', '已闭环', '办结', '已退回',
    '退回补充', '退回', '高危', '高风险', '严重', '中危', '中等', '低危', '轻微',
    '超期', '逾期', '超时', '时效', '过期', '消防', '用电', '电气', '设施', '环境卫生', '环境',
    '实验室', '道路通行', '交通', '其他'])) {
    return true;
  }
  return mockMatchBuilding(text) !== null;
}

function mockFilterHazards(scope: Hazard[], text: string): Hazard[] {
  let list: Hazard[] = scope.slice();
  if (mockContainsAny(text, ['待派单', '待处理', '未派单', '待分配'])) {
    list = list.filter((h: Hazard) => h.status === 'pending');
  } else if (text.indexOf('已派单') >= 0) {
    list = list.filter((h: Hazard) => h.status === 'dispatched');
  } else if (mockContainsAny(text, ['处理中', '处置中', '正在处理'])) {
    list = list.filter((h: Hazard) => h.status === 'processing');
  } else if (mockContainsAny(text, ['待验收', '待复核', '待审核'])) {
    list = list.filter((h: Hazard) => h.status === 'reviewing');
  } else if (mockContainsAny(text, ['已归档', '归档', '已闭环', '办结'])) {
    list = list.filter((h: Hazard) => h.status === 'closed');
  } else if (mockContainsAny(text, ['已退回', '退回补充', '退回'])) {
    list = list.filter((h: Hazard) => h.status === 'returned');
  }
  if (mockContainsAny(text, ['超期', '逾期', '超时', '时效', '过期'])) {
    list = list.filter((h: Hazard) => mockIsOverdue(h));
  }
  if (mockContainsAny(text, ['高危', '高风险', '严重'])) {
    list = list.filter((h: Hazard) => h.severity === 'high');
  } else if (mockContainsAny(text, ['中危', '中等'])) {
    list = list.filter((h: Hazard) => h.severity === 'medium');
  } else if (mockContainsAny(text, ['低危', '轻微'])) {
    list = list.filter((h: Hazard) => h.severity === 'low');
  }
  const b: Building | null = mockMatchBuilding(text);
  if (b !== null) {
    list = list.filter((h: Hazard) => h.building_id === b.id);
  }
  const cats: string[] = ['fire', 'electric', 'facility', 'environment', 'lab', 'traffic', 'other'];
  for (let i = 0; i < cats.length; i++) {
    if (text.indexOf(categoryLabel(cats[i])) >= 0) {
      list = list.filter((h: Hazard) => h.category === cats[i]);
      break;
    }
  }
  return list;
}

function mockListText(items: Hazard[]): string {
  if (items.length === 0) {
    return '暂无。';
  }
  const parts: string[] = [];
  const maxN: number = items.length > 5 ? 5 : items.length;
  for (let i = 0; i < maxN; i++) {
    const h: Hazard = items[i];
    const over: string = mockIsOverdue(h) ? ' · 超期' : '';
    parts.push(h.code + ' ' + h.title + '（' + severityLabel(h.severity) + '·' + h.building_name + '·' +
      statusLabel(h.status) + over + '）');
  }
  let text: string = parts.join('\n');
  if (items.length > 5) {
    text = text + '\n……共 ' + items.length.toString() + ' 条。';
  }
  return text;
}

function mockSummary(visible: Hazard[]): string {
  const statuses: string[] = ['pending', 'dispatched', 'processing', 'reviewing', 'closed', 'returned'];
  const parts: string[] = [];
  for (let i = 0; i < statuses.length; i++) {
    let count: number = 0;
    for (let j = 0; j < visible.length; j++) {
      if (visible[j].status === statuses[i]) {
        count++;
      }
    }
    if (count > 0) {
      parts.push(statusLabel(statuses[i]) + ' ' + count.toString());
    }
  }
  if (parts.length === 0) {
    parts.push('暂无事件');
  }
  let high: number = 0;
  let overdue: number = 0;
  for (let i = 0; i < visible.length; i++) {
    if (visible[i].severity === 'high') {
      high++;
    }
    if (mockIsOverdue(visible[i])) {
      overdue++;
    }
  }
  return '当前可见事件共 ' + visible.length.toString() + ' 条：' + parts.join('，') +
    '；其中高危 ' + high.toString() + ' 条，超期 ' + overdue.toString() + ' 条。';
}

function mockLastUserText(history: AssistantMessage[]): string {
  for (let i = history.length - 1; i >= 0; i--) {
    if (history[i].role === 'user') {
      return history[i].text;
    }
  }
  return '';
}

function mockGuide(): string {
  return '我可以帮你查询当前可见的隐患数据，例如：\n' +
    '· 「待处理有多少」\n· 「高危事件有哪些」\n· 「体育馆隐患」\n· 「当前超期情况」\n' +
    '也可以让我协助：上报人「帮我上报：3实验楼二楼消防通道堆放纸箱」，管理员「把 XJ-MOCK-0006 派给处置员06」。';
}

function mockRuleAnswer(user: UserInfo, message: string, history: AssistantMessage[]): string {
  const q: string = message.trim();
  if (q.length === 0) {
    return '请描述你想了解的隐患信息。\n' + mockGuide();
  }
  const visible: Hazard[] = mockVisibleHazards(user);
  let scope: Hazard[] = visible;
  const prevText: string = mockLastUserText(history);
  const continuation: boolean = mockContainsAny(q, ['其中', '里面', '这些', '上述', '刚才']) ||
    (q.endsWith('呢') && prevText.length > 0);
  if (continuation && prevText.length > 0) {
    scope = mockFilterHazards(visible, prevText);
  }
  if (mockHasFilterHint(q) || continuation) {
    const items: Hazard[] = mockFilterHazards(scope, q);
    return '筛选（' + q + '）共 ' + items.length.toString() + ' 条：\n' + mockListText(items);
  }
  if (mockContainsAny(q, ['多少', '几', '统计', '汇总', '总数', '概况', '概览', '分布', '情况',
    '数量', '有哪些', '哪些', '清单'])) {
    return mockSummary(visible);
  }
  return mockGuide();
}

function mockIsCreateIntent(q: string): boolean {
  if (q.indexOf('上报：') >= 0 || q.indexOf('上报:') >= 0) {
    return true;
  }
  const triggers: string[] = ['帮我上报', '我要上报', '我想上报', '替我上报', '提交上报', '新建上报',
    '创建上报', '报个隐患', '上报隐患'];
  for (let i = 0; i < triggers.length; i++) {
    if (q.indexOf(triggers[i]) >= 0) {
      return true;
    }
  }
  return q.indexOf('上报') === 0;
}

function mockCreateDescription(q: string): string {
  let desc: string = q;
  const c1: number = q.indexOf('：');
  const c2: number = q.indexOf(':');
  let colon: number = -1;
  if (c1 >= 0 && (c2 < 0 || c1 < c2)) {
    colon = c1;
  } else if (c2 >= 0) {
    colon = c2;
  }
  if (colon >= 0) {
    desc = q.substring(colon + 1);
  } else {
    const triggers: string[] = ['帮我上报', '我要上报', '我想上报', '替我上报', '提交上报', '新建上报',
      '创建上报', '报个隐患', '上报隐患', '上报'];
    for (let i = 0; i < triggers.length; i++) {
      if (desc.indexOf(triggers[i]) === 0) {
        desc = desc.substring(triggers[i].length);
        break;
      }
    }
  }
  desc = desc.trim();
  if (desc.endsWith('。')) {
    desc = desc.substring(0, desc.length - 1);
  }
  return desc.trim();
}

function mockCreateAction(user: UserInfo, q: string): MockAssistantParseResult | null {
  if (!mockIsCreateIntent(q)) {
    return null;
  }
  const desc: string = mockCreateDescription(q);
  const building: Building | null = mockMatchBuilding(q);
  if (desc.length === 0) {
    return new MockAssistantParseResult('请补充隐患的具体描述，例如：帮我上报：3实验楼二楼消防通道堆放纸箱。', null);
  }
  if (building === null) {
    return new MockAssistantParseResult('我识别到你想上报隐患，但还没确定具体楼栋。请补充楼栋名称（如：3实验楼、2教学楼、体育馆），或前往上报页手动填写。', null);
  }
  if (desc.length > 200) {
    return new MockAssistantParseResult('隐患描述不能超过 200 字，请精简后重试。', null);
  }
  const summary: string = '创建上报 · ' + building.name + '：' + desc;
  const action: AssistantAction = {
    type: 'create_report', summary: summary, hazard_id: 0, hazard_code: '', assignee_id: 0,
    assignee_name: '', department: '', deadline_hours: 0, remark: '', description: desc,
    building_id: building.id, building_name: building.name, location_detail: ''
  };
  const reply: string = '已根据你的描述生成上报草稿，请确认后提交：\n' + summary +
    '\n（暂不支持配图，如需配图请前往上报页手动上报）';
  return new MockAssistantParseResult(reply, action);
}

function mockIsDispatchIntent(q: string): boolean {
  if (mockContainsAny(q, ['改派', '指派', '派给', '分配给'])) {
    return true;
  }
  if (q.indexOf('派单') >= 0 && mockContainsAny(q, ['把', '请', '帮我', '将', '派单给'])) {
    return true;
  }
  return q.indexOf('派单') === 0;
}

function mockExtractCode(q: string): string {
  const upper: string = q.toUpperCase();
  const idx: number = upper.indexOf('XJ-');
  if (idx < 0) {
    return '';
  }
  let end: number = idx + 3;
  while (end < upper.length && end < idx + 16) {
    const ch: string = upper.substring(end, end + 1);
    if (ch === ' ' || ch === '，' || ch === '。' || ch === '、') {
      break;
    }
    end++;
  }
  return upper.substring(idx, end);
}

function mockDispatchAction(user: UserInfo, q: string): MockAssistantParseResult | null {
  if (!mockIsDispatchIntent(q)) {
    return null;
  }
  if (!isManager(user)) {
    return new MockAssistantParseResult('只有管理员可以派单/改派。请前往事件详情页由管理员操作，或联系管理员处理。', null);
  }
  const visible: Hazard[] = mockVisibleHazards(user);
  const code: string = mockExtractCode(q);
  let target: Hazard | null = null;
  if (code.length > 0) {
    for (let i = 0; i < visible.length; i++) {
      if (visible[i].code.toUpperCase() === code) {
        target = visible[i];
        break;
      }
    }
    if (target === null) {
      return new MockAssistantParseResult(
        '未找到编号为 ' + code + ' 的事件（可能已合并、撤回或不在可见范围内），请核对编号。', null);
    }
  } else {
    const candidates: Hazard[] = [];
    for (let i = 0; i < visible.length; i++) {
      if (visible[i].title.length > 0 && q.indexOf(visible[i].title) >= 0) {
        candidates.push(visible[i]);
      }
    }
    if (candidates.length === 1) {
      target = candidates[0];
    } else if (candidates.length > 1) {
      const lines: string[] = [];
      for (let i = 0; i < candidates.length && i < 5; i++) {
        const c: Hazard = candidates[i];
        lines.push(c.code + '「' + c.title + '」(' + statusLabel(c.status) + ')');
      }
      return new MockAssistantParseResult('匹配到多个事件，请用事件编号确认：\n' + lines.join('\n'), null);
    } else {
      return new MockAssistantParseResult('没有找到匹配的事件。请提供事件编号（如 XJ-MOCK-0006）或标题关键词。', null);
    }
  }
  if (target === null) {
    return new MockAssistantParseResult('没有找到匹配的事件。请提供事件编号或标题关键词。', null);
  }
  const hazard: Hazard = target;
  if (hazard.status !== 'pending' && hazard.status !== 'dispatched') {
    return new MockAssistantParseResult('事件 ' + hazard.code + '「' + hazard.title + '」当前状态为「' +
      statusLabel(hazard.status) + '」，不支持派单/改派，请前往事件详情页查看。', null);
  }
  const agents: UserInfo[] = [];
  const matchedAgents: UserInfo[] = [];
  for (let i = 0; i < mockStore.users.length; i++) {
    const u: UserInfo = mockStore.users[i];
    if (u.role !== 'agent') {
      continue;
    }
    agents.push(u);
    if (u.name.length > 0 && q.indexOf(u.name) >= 0) {
      matchedAgents.push(u);
    }
  }
  if (matchedAgents.length === 0) {
    const names: string[] = [];
    for (let i = 0; i < agents.length; i++) {
      names.push(agents[i].name);
    }
    return new MockAssistantParseResult('请指定要派给的处置人姓名（可选：' + names.join('、') + '）。', null);
  }
  if (matchedAgents.length > 1) {
    const names: string[] = [];
    for (let i = 0; i < matchedAgents.length; i++) {
      names.push(matchedAgents[i].name + '（' + matchedAgents[i].dept + '）');
    }
    return new MockAssistantParseResult('匹配到多个处置人，请明确姓名：' + names.join('、') + '。', null);
  }
  const assignee: UserInfo = matchedAgents[0];
  const dept: string = assignee.dept;
  const hours: number = 24;
  const summary: string = '派单 · ' + hazard.code + '「' + hazard.title + '」→ ' + dept + ' · ' +
    assignee.name + '（时限 ' + hours.toString() + ' 小时）';
  const action: AssistantAction = {
    type: 'dispatch', summary: summary, hazard_id: hazard.id, hazard_code: hazard.code,
    assignee_id: assignee.id, assignee_name: assignee.name, department: dept,
    deadline_hours: hours, remark: '', description: '', building_id: 0, building_name: '',
    location_detail: ''
  };
  return new MockAssistantParseResult('已为你准备派单操作，请确认后执行：\n' + summary, action);
}

export class MockRepository extends HazardRepository {
  private activeUser: UserInfo | null = null;
  private snapshot: Hazard[] = [];
  private assistantDone: Map<string, AssistantExecuteData> = new Map<string, AssistantExecuteData>();

  getUsers(role: string): Promise<UserInfo[]> {
    let list: UserInfo[] = mockStore.users.slice();
    if (role.length > 0) {
      list = list.filter((u: UserInfo) => u.role === role);
    }
    return Promise.resolve(list);
  }

  login(username: string, _password: string): Promise<LoginResult> {
    const user: UserInfo | undefined = mockStore.users.find((u: UserInfo) => u.username === username.trim());
    if (user === undefined) {
      return Promise.reject(new AppError('请选择有效的离线演示账号', 40110));
    }
    // 演示身份只保留在进程内，不签发或存储令牌。
    this.activeUser = user;
    const result: LoginResult = {
      token: '',
      expires_at: '',
      user: user
    };
    return Promise.resolve(result);
  }

  logout(): Promise<void> {
    this.activeUser = null;
    return Promise.resolve();
  }

  me(): Promise<UserInfo> {
    const user: UserInfo | null = this.activeUser;
    if (user === null) {
      return Promise.reject(new AppError('登录已失效，请重新登录', 40111));
    }
    return Promise.resolve(user);
  }

  getBuildings(): Promise<Building[]> {
    return Promise.resolve(mockStore.buildings.slice());
  }

  listHazards(query: HazardQuery): Promise<HazardListData> {
    let list: Hazard[] = mockStore.hazards.slice();
    if (query.reporterId > 0) {
      list = list.filter((h: Hazard) => h.reporter_id === query.reporterId);
    }
    if (query.assigneeId > 0) {
      list = list.filter((h: Hazard) => h.assignee_id === query.assigneeId);
    }
    if (!query.includeMerged) {
      list = list.filter((h: Hazard) => h.status !== 'merged');
    }
    // 可见性口径与后端一致：withdrawn 全部隐藏；returned 仅上报人（reporterId）可见
    list = list.filter((h: Hazard) => h.status !== 'withdrawn');
    if (query.reporterId <= 0) {
      list = list.filter((h: Hazard) => h.status !== 'returned');
    }
    list = list.sort((a: Hazard, b: Hazard) => {
      if (a.created_at === b.created_at) {
        return b.id - a.id;
      }
      return a.created_at < b.created_at ? 1 : -1;
    });
    this.snapshot = list.slice();
    const data: HazardListData = { list: list, total: list.length };
    return Promise.resolve(data);
  }

  getDetail(operatorId: number, hazardId: number): Promise<HazardDetail> {
    const h: Hazard = findHazard(hazardId);
    const imgs: HazardImage[] = mockStore.images.filter((i: HazardImage) => i.hazard_id === hazardId);
    const tlRaw: TimelineEvent[] = mockStore.timelines.get(hazardId) || [];
    const tl: TimelineEvent[] = tlRaw.slice().sort((a: TimelineEvent, b: TimelineEvent) => a.id - b.id);
    const ai: AiResult = buildAiFull(h.category, h.severity, h.building_name, h.location_detail,
      h.description, h.report_count);
    const detail: HazardDetail = {
      hazard: h, images: imgs, timeline: tl, ai_result: ai, last_rectify: this.lastRectify(hazardId)
    };
    return Promise.resolve(detail);
  }

  /** 由提交历史派生「最近一次被驳回的整改」快照 */
  private lastRectify(hazardId: number): LastRectify {
    const tlRaw: TimelineEvent[] = mockStore.timelines.get(hazardId) || [];
    let note: string = '';
    let submittedAt: string = '';
    let reason: string = '';
    let rejectedAt: string = '';
    for (let i = 0; i < tlRaw.length; i++) {
      const ev: TimelineEvent = tlRaw[i];
      if (ev.action === 'submitted' && (submittedAt.length === 0 || ev.created_at >= submittedAt)) {
        note = this.after(ev.content, '提交整改：', '（附');
        submittedAt = ev.created_at;
      }
      if (ev.action === 'rejected' && (rejectedAt.length === 0 || ev.created_at >= rejectedAt)) {
        reason = this.after(ev.content, '验收驳回：', '');
        rejectedAt = ev.created_at;
      }
    }
    const allAfter: HazardImage[] = mockStore.images.filter((i: HazardImage) =>
      i.hazard_id === hazardId && i.kind === 'after');
    const matched: HazardImage[] = allAfter.filter((i: HazardImage) =>
      submittedAt.length === 0 || i.created_at === submittedAt);
    const after: HazardImage[] = matched.length > 0 ? matched : allAfter;
    const exist: boolean = submittedAt.length > 0 && (note.length > 0 || after.length > 0);
    return {
      exist: exist, note: note, images: exist ? after : [],
      reject_reason: reason, submitted_at: submittedAt
    };
  }

  /** 取 content 中 prefix 之后、可选 suffix 之前的文本 */
  private after(content: string, prefix: string, suffix: string): string {
    const start: number = content.indexOf(prefix);
    if (start < 0) {
      return '';
    }
    let text: string = content.substring(start + prefix.length);
    if (suffix.length > 0) {
      const end: number = text.indexOf(suffix);
      if (end >= 0) {
        text = text.substring(0, end);
      }
    }
    return text.trim();
  }

  createHazard(context: common.UIAbilityContext, reporterId: number,
    draft: CreateHazardDraft): Promise<CreateHazardResult> {
    return Promise.resolve(this.createHazardCore(reporterId, draft));
  }

  /** 创建上报核心（无图片上下文依赖，供页面上报与助手写操作复用） */
  private createHazardCore(reporterId: number, draft: CreateHazardDraft): CreateHazardResult {
    const reporter: UserInfo = findUser(reporterId);
    let building: Building | null = null;
    for (let i = 0; i < mockStore.buildings.length; i++) {
      if (mockStore.buildings[i].id === draft.buildingId) {
        building = mockStore.buildings[i];
      }
    }
    if (building === null) {
      throw new AppError('楼栋不存在', 40403);
    }
    const desc: string = checkDescription(draft.description);
    checkLocation(draft.locationDetail);
    checkImageCount(draft.images.length, false);
    const locTrim: string = draft.locationDetail.trim();
    const now: string = isoAfter(0);
    const analyzed: string[] = analyzeMock(desc);
    const category: string = analyzed[0];
    const severity: string = analyzed[1];
    const ai: AiResult = buildAiFull(category, severity, building.name, locTrim, desc, 1);

    const dup: Hazard | null = findDuplicate(draft.buildingId, desc, category);
    if (dup !== null) {
      return this.mergeInto(dup, desc, locTrim, draft, reporter, building, now);
    }

    const rule: DispatchRule = matchRule(category, severity);
    const agent: UserInfo | null = this.pickAgent(rule.department);
    const newId: number = mockStore.nextId();
    const code: string = 'XJ-' + mockStore.dateCode() + '-' + newId.toString();
    const title: string = mockTitle(category, desc);
    const hazard: Hazard = {
      id: newId, code: code, title: title, description: desc, category: category, severity: severity,
      severity_reason: '规则引擎研判：命中「' + category + '」特征，判定为' + severityLabelText(severity) + '。',
      priority: priorityForSeverity(severity),
      building_id: draft.buildingId, building_name: building.name, location_detail: locTrim,
      status: agent === null ? 'pending' : 'dispatched', reporter_id: reporter.id, reporter_name: reporter.name,
      assignee_id: agent === null ? null : agent.id, assignee_name: agent === null ? null : agent.name,
      department: rule.department, deadline_hours: rule.hours, deadline_at: isoAfter(rule.hours),
      report_count: 1, merged_into_id: null, ai_mode: 'fallback', created_at: now, updated_at: now, closed_at: null
    };
    mockStore.hazards.unshift(hazard);
    this.addImages(newId, draft.images.length, 'before', now);
    const loc: string = building.name + locTrim;
    const ruleStr: string = category + '/' + severity;
    mockStore.pushTimeline(newId, reporter.id, reporter.name, 'created',
      '提交隐患上报：' + title + '（' + loc + '）', now);
    mockStore.pushTimeline(newId, null, 'AI 研判助手', 'ai_classified',
      '研判为「' + categoryLabelText(category) + ' · ' + severityLabelText(severity) + '」：' + hazard.severity_reason, now);
    if (agent !== null) {
      mockStore.pushTimeline(newId, null, '自动派单引擎', 'dispatched',
        '按规则 ' + ruleStr + ' → ' + rule.department + ' / ' + rule.hours.toString() + 'h 自动派单至 ' +
        rule.department + ' · ' + agent.name + '，时限 ' + rule.hours.toString() + ' 小时', now);
      mockStore.pushNotification(agent.id, newId, 'task',
        '新任务：' + code + '「' + title + '」，' + loc + '，请在 ' + rule.hours.toString() + ' 小时内处置', now);
      mockStore.pushNotification(reporter.id, newId, 'report',
        '上报成功：' + code + '「' + title + '」已自动派单给 ' + rule.department + ' · ' + agent.name + '，时限 ' +
        rule.hours.toString() + ' 小时，可在详情查看临时应对建议', now);
    } else {
      mockStore.pushNotification(reporter.id, newId, 'report',
        '上报成功：' + code + '「' + title + '」已受理，等待人工派单，可在详情查看临时应对建议', now);
    }
    const created: CreateHazardResult = {
      hazard: hazard, ai_result: ai,
      dispatch: { rule_matched: ruleStr + ' → ' + rule.department + ' / ' + rule.hours.toString() + 'h', auto: true },
      duplicate_of: null
    };
    return created;
  }

  accept(operatorId: number, hazardId: number): Promise<Hazard> {
    const h: Hazard = findHazard(hazardId);
    const op: UserInfo = findUser(operatorId);
    if (op.role !== 'agent' && op.role !== 'admin') {
      throw new AppError('只有处置人可以接单', 40302);
    }
    if (h.status === 'pending') {
      throw new AppError('该事件尚未派单，无法接单', 40901);
    }
    if (h.status !== 'dispatched') {
      throw new AppError('当前状态不可接单', 40902);
    }
    if (h.assignee_id !== null && h.assignee_id !== operatorId) {
      throw new AppError('该任务已指派给 ' + (h.assignee_name || '其他处置人') + '，无法接单', 40303);
    }
    const now: string = isoAfter(0);
    h.status = 'processing';
    h.assignee_id = op.id;
    h.assignee_name = op.name;
    h.updated_at = now;
    mockStore.pushTimeline(hazardId, op.id, op.name, 'accepted', op.name + ' 已接单，开始处理', now);
    mockStore.pushNotification(h.reporter_id, hazardId, 'progress', '您上报的 ' + h.code + ' 已由 ' + op.name + ' 接单处理', now);
    return Promise.resolve(h);
  }

  submitRectify(context: common.UIAbilityContext, operatorId: number, hazardId: number,
    note: string, images: UploadDraftFile[]): Promise<Hazard> {
    const h: Hazard = findHazard(hazardId);
    const op: UserInfo = findUser(operatorId);
    if (h.status !== 'processing') {
      throw new AppError('当前状态不可提交整改', 40903);
    }
    if (h.assignee_id !== operatorId) {
      throw new AppError('只有处置人本人可以提交整改', 40304);
    }
    const text: string = checkNote(note);
    const existing: HazardImage[] = mockStore.images.filter((i: HazardImage) =>
      i.hazard_id === hazardId && i.kind === 'after');
    const reuse: boolean = images.length === 0 && existing.length > 0;
    checkImageCount(images.length, !reuse);
    const now: string = isoAfter(0);
    h.status = 'reviewing';
    h.updated_at = now;
    if (!reuse) {
      this.addImages(hazardId, images.length, 'after', now);
    }
    const count: number = reuse ? existing.length : images.length;
    const suffix: string = reuse ? ' · 沿用上次整改照片' : '';
    mockStore.pushTimeline(hazardId, op.id, op.name, 'submitted',
      '提交整改：' + text + '（附 ' + count.toString() + ' 张整改后照片' + suffix + '）', now);
    mockStore.pushNotification(h.reporter_id, hazardId, 'progress', '您上报的 ' + h.code + ' 已提交整改，等待验收', now);
    const admins: UserInfo[] = mockStore.users.filter((u: UserInfo) => u.role === 'admin');
    for (let i = 0; i < admins.length; i++) {
      mockStore.pushNotification(admins[i].id, hazardId, 'review',
        '待验收：' + h.code + '「' + h.title + '」已提交整改，请及时验收', now);
    }
    return Promise.resolve(h);
  }

  review(operatorId: number, hazardId: number, decision: string, remark: string): Promise<Hazard> {
    const h: Hazard = findHazard(hazardId);
    const op: UserInfo = findUser(operatorId);
    if (!canReview(op, h)) {
      if (h.status !== 'reviewing') {
        throw new AppError('当前状态不可验收', 40904);
      }
      if (!isManager(op)) {
        throw new AppError('只有主管或管理员可以验收', 40305);
      }
      throw new AppError('不能验收自己上报的事件', 40322);
    }
    const now: string = isoAfter(0);
    if (decision === 'pass') {
      h.status = 'closed';
      h.closed_at = now;
      h.updated_at = now;
      const text: string = remark.trim().length > 0 ? remark.trim() : '整改到位，验收通过，事件归档。';
      mockStore.pushTimeline(hazardId, op.id, op.name, 'closed', '验收通过：' + text, now);
      mockStore.pushNotification(h.reporter_id, hazardId, 'closed', '您上报的 ' + h.code + ' 已验收通过并归档', now);
      if (h.assignee_id !== null) {
        mockStore.pushNotification(h.assignee_id, hazardId, 'closed', '任务 ' + h.code + ' 已验收通过并归档，感谢处置', now);
      }
    } else {
      if (remark.trim().length === 0) {
        throw new AppError('驳回时必须填写驳回原因', 40032);
      }
      h.status = 'processing';
      h.updated_at = now;
      mockStore.pushTimeline(hazardId, op.id, op.name, 'rejected', '验收驳回：' + remark.trim(), now);
      if (h.assignee_id !== null) {
        mockStore.pushNotification(h.assignee_id, hazardId, 'rejected',
          '任务 ' + h.code + ' 验收被驳回：' + remark.trim() + '，请重新整改', now);
      }
      mockStore.pushNotification(h.reporter_id, hazardId, 'progress',
        '您上报的 ' + h.code + ' 整改未通过验收，已退回处置人重新整改', now);
    }
    return Promise.resolve(h);
  }

  /** 权限口径与后端 permissions.can_set_priority 一致：permissions 优先，缺失时回退 is_super / is_supervisor */
  private canSetPriority(user: UserInfo): boolean {
    const perms = user.permissions;
    if (perms !== undefined && perms !== null) {
      const flag: boolean | undefined = perms.can_set_priority;
      if (flag !== undefined && flag !== null) {
        return flag === true;
      }
    }
    return user.is_super === 1 || user.is_supervisor === 1;
  }

  setPriority(operatorId: number, hazardId: number, priority: string, remark: string): Promise<Hazard> {
    const h: Hazard = findHazard(hazardId);
    const op: UserInfo = findUser(operatorId);
    if (!this.canSetPriority(op)) {
      throw new AppError('只有主管或管理员可以调整优先级', 40311);
    }
    if (PRIORITY_KEYS.indexOf(priority) < 0) {
      throw new AppError('优先级取值不合法', 40081);
    }
    const text: string = remark.trim();
    if (text.length > 200) {
      throw new AppError('优先级调整备注不能超过 200 字', 40082);
    }
    const now: string = isoAfter(0);
    const old: string = effectivePriority(h.priority, h.severity);
    h.priority = priority;
    h.updated_at = now;
    mockStore.pushTimeline(hazardId, op.id, op.name, 'priority',
      '调整优先级：' + priorityLabel(old) + ' → ' + priorityLabel(priority) +
        (text.length > 0 ? '，备注：' + text : ''), now);
    if (h.assignee_id !== null && h.assignee_id !== op.id) {
      mockStore.pushNotification(h.assignee_id, hazardId, 'progress',
        h.code + '「' + h.title + '」优先级调整为 ' + priorityLabel(priority) +
          (text.length > 0 ? '：' + text : ''), now);
    }
    return Promise.resolve(h);
  }

  dispatch(operatorId: number, hazardId: number, assigneeId: number, department: string,
    deadlineHours: number, remark: string): Promise<Hazard> {
    const h: Hazard = findHazard(hazardId);
    const op: UserInfo = findUser(operatorId);
    if (!isManager(op)) {
      throw new AppError('只有管理员可以人工派单', 40306);
    }
    const assignee: UserInfo = findUser(assigneeId);
    if (assignee.role !== 'agent') {
      throw new AppError('只能派单给处置人', 40051);
    }
    if (h.status !== 'pending' && h.status !== 'dispatched') {
      throw new AppError('当前状态不可派单', 40905);
    }
    const hours: number = checkDispatchHours(deadlineHours);
    const deptInput: string = department.trim();
    if (deptInput.length > 50) {
      throw new AppError('责任部门名称不能超过 50 字', 40054);
    }
    const dept: string = deptInput.length > 0 ? deptInput : assignee.dept;
    const now: string = isoAfter(0);
    h.status = 'dispatched';
    h.assignee_id = assignee.id;
    h.assignee_name = assignee.name;
    h.department = dept;
    h.deadline_hours = hours;
    h.deadline_at = isoAfter(hours);
    h.updated_at = now;
    const extra: string = remark.trim().length > 0 ? '；备注：' + remark.trim() : '';
    mockStore.pushTimeline(hazardId, op.id, op.name, 'dispatched',
      op.name + ' 人工派单至 ' + dept + ' · ' + assignee.name + '，时限 ' + hours.toString() + ' 小时' + extra, now);
    mockStore.pushNotification(assignee.id, hazardId, 'task',
      '新任务：' + h.code + '「' + h.title + '」，已由管理员派单给你，请在 ' + hours.toString() + ' 小时内处置', now);
    mockStore.pushNotification(h.reporter_id, hazardId, 'progress',
      '您上报的 ' + h.code + ' 已派单给 ' + dept + ' · ' + assignee.name + '，时限 ' + hours.toString() + ' 小时', now);
    return Promise.resolve(h);
  }

  addComment(actorId: number, hazardId: number, content: string): Promise<TimelineEvent> {
    const h: Hazard = findHazard(hazardId);
    const op: UserInfo = findUser(actorId);
    const text: string = checkComment(content);
    const now: string = isoAfter(0);
    h.updated_at = now;
    const ev: TimelineEvent = mockStore.pushTimeline(hazardId, op.id, op.name, 'comment', text, now);
    if (h.assignee_id !== null && op.id === h.assignee_id) {
      mockStore.pushNotification(h.reporter_id, hazardId, 'comment', op.name + ' 补充了说明：' + text, now);
    } else if (op.id === h.reporter_id) {
      if (h.assignee_id !== null) {
        mockStore.pushNotification(h.assignee_id, hazardId, 'comment', op.name + ' 补充了说明：' + text, now);
      }
    } else {
      mockStore.pushNotification(h.reporter_id, hazardId, 'comment', op.name + ' 补充了说明：' + text, now);
      if (h.assignee_id !== null) {
        mockStore.pushNotification(h.assignee_id, hazardId, 'comment', op.name + ' 补充了说明：' + text, now);
      }
    }
    return Promise.resolve(ev);
  }

  getNotifications(userId: number): Promise<NotificationItem[]> {
    const list: NotificationItem[] = mockStore.notifications.filter((n: NotificationItem) => n.user_id === userId);
    return Promise.resolve(list.slice().sort((a: NotificationItem, b: NotificationItem) => b.id - a.id));
  }

  readNotification(userId: number, notificationId: number): Promise<void> {
    for (let i = 0; i < mockStore.notifications.length; i++) {
      if (mockStore.notifications[i].id === notificationId && mockStore.notifications[i].user_id === userId) {
        mockStore.notifications[i].is_read = 1;
      }
    }
    return Promise.resolve();
  }

  /** 对齐新后端：本人 + 主事件或其直接合并子事件 + 未读，返回本次置为已读条数 */
  readHazardNotifications(userId: number, hazardId: number, detail: HazardDetail): Promise<number> {
    const targets: number[] = this.mockRelatedHazardIds(hazardId);
    let count: number = 0;
    for (let i = 0; i < mockStore.notifications.length; i++) {
      const n: NotificationItem = mockStore.notifications[i];
      if (n.user_id === userId && n.is_read === 0 && targets.indexOf(n.hazard_id) >= 0) {
        n.is_read = 1;
        count++;
      }
    }
    return Promise.resolve(count);
  }

  /** 主事件 + 其直接合并子事件；打开子事件不反向覆盖主事件 */
  private mockRelatedHazardIds(hazardId: number): number[] {
    const ids: number[] = [hazardId];
    for (let i = 0; i < mockStore.hazards.length; i++) {
      const h: Hazard = mockStore.hazards[i];
      if (h.id !== hazardId && h.status === 'merged' && h.merged_into_id === hazardId) {
        ids.push(h.id);
      }
    }
    return ids;
  }

  getHazardSnapshot(): Hazard[] {
    return mockStore.hazards.slice();
  }

  assistantChat(userId: number, message: string, history: AssistantMessage[]): Promise<AssistantChatData> {
    const found: UserInfo | null = mockFindUser(userId);
    if (found === null) {
      return Promise.reject(new AppError('用户不存在', 40401));
    }
    const user: UserInfo = found;
    const q: string = message.trim();
    if (q.length === 0) {
      const emptyData: AssistantChatData = {
        reply: '请描述你想了解的隐患信息。\n' + mockGuide(), model_used: 'rule', degraded: true, action: null
      };
      return Promise.resolve(emptyData);
    }
    const createRes: MockAssistantParseResult | null = mockCreateAction(user, q);
    if (createRes !== null) {
      const cd: AssistantChatData = {
        reply: createRes.reply, model_used: 'rule', degraded: true, action: createRes.action
      };
      return Promise.resolve(cd);
    }
    const dispatchRes: MockAssistantParseResult | null = mockDispatchAction(user, q);
    if (dispatchRes !== null) {
      const dd: AssistantChatData = {
        reply: dispatchRes.reply, model_used: 'rule', degraded: true, action: dispatchRes.action
      };
      return Promise.resolve(dd);
    }
    const data: AssistantChatData = {
      reply: mockRuleAnswer(user, q, history), model_used: 'rule', degraded: true, action: null
    };
    return Promise.resolve(data);
  }

  assistantExecute(userId: number, actionType: string, requestId: string,
    action: AssistantAction): Promise<AssistantExecuteData> {
    const key: string = userId.toString() + ':' + actionType + ':' + requestId;
    const cached: AssistantExecuteData | undefined = this.assistantDone.get(key);
    if (cached !== undefined) {
      return Promise.resolve(cached);
    }
    if (actionType === 'create_report') {
      try {
        const draft: CreateHazardDraft = new CreateHazardDraft(action.description, action.building_id,
          action.location_detail, []);
        const res: CreateHazardResult = this.createHazardCore(userId, draft);
        const h: Hazard = res.hazard;
        const msg: string = res.duplicate_of !== null
          ? '已提交并合并到已有事件 ' + h.code + '「' + h.title + '」'
          : '已创建上报 ' + h.code + '「' + h.title + '」';
        const data: AssistantExecuteData = { type: 'create_report', message: msg, hazard: h };
        this.assistantDone.set(key, data);
        return Promise.resolve(data);
      } catch (err) {
        if (err instanceof AppError) {
          return Promise.reject(err);
        }
        return Promise.reject(new AppError('创建上报失败', 40000));
      }
    }
    if (actionType === 'dispatch') {
      const hours: number = action.deadline_hours > 0 ? action.deadline_hours : 24;
      try {
        return this.dispatch(userId, action.hazard_id, action.assignee_id, action.department, hours, action.remark)
          .then((h: Hazard) => {
            const dept: string = h.department !== null ? h.department : '';
            const assignee: string = h.assignee_name !== null ? h.assignee_name : '';
            const msg: string = '已派单：' + h.code + '「' + h.title + '」→ ' + dept + ' · ' + assignee +
              '（时限 ' + h.deadline_hours.toString() + ' 小时）';
            const data: AssistantExecuteData = { type: 'dispatch', message: msg, hazard: h };
            this.assistantDone.set(key, data);
            return data;
          });
      } catch (err) {
        if (err instanceof AppError) {
          return Promise.reject(err);
        }
        return Promise.reject(new AppError('派单失败', 40000));
      }
    }
    return Promise.reject(new AppError('不支持的助手动作类型', 40062));
  }

  returnHazard(operatorId: number, hazardId: number, reason: string): Promise<Hazard> {
    const h: Hazard = findHazard(hazardId);
    const op: UserInfo = findUser(operatorId);
    if (!canReturn(op, h)) {
      if (!isManager(op)) {
        throw new AppError('只有主管或管理员可以退回补充', 40308);
      }
      if (h.reporter_id === op.id) {
        throw new AppError('不能退回自己上报的事件', 40323);
      }
      throw new AppError('当前状态不可退回', 40906);
    }
    const text: string = reason.trim();
    if (text.length === 0) {
      throw new AppError('请填写退回原因', 40035);
    }
    const now: string = isoAfter(0);
    h.status = 'returned';
    h.updated_at = now;
    mockStore.pushTimeline(hazardId, op.id, op.name, 'returned', '退回补充：' + text, now);
    mockStore.pushNotification(h.reporter_id, hazardId, 'returned',
      '您上报的 ' + h.code + ' 被退回补充：' + text + '。请修改后重新上报', now);
    return Promise.resolve(h);
  }

  withdrawHazard(operatorId: number, hazardId: number): Promise<Hazard> {
    const h: Hazard = findHazard(hazardId);
    const op: UserInfo = findUser(operatorId);
    if (h.reporter_id !== op.id) {
      throw new AppError('只有上报人本人可以撤回上报', 40310);
    }
    if (h.status !== 'pending' && h.status !== 'dispatched' && h.status !== 'returned') {
      throw new AppError('当前状态（' + statusLabel(h.status) + '）不可撤回', 40907);
    }
    const childCount: number = mockStore.hazards.filter((c: Hazard) => c.merged_into_id === h.id).length;
    if (childCount > 0 || (h.report_count ?? 1) > 1) {
      const people: number = Math.max(h.report_count ?? 1, childCount + 1);
      throw new AppError('该事件已有 ' + people.toString() + ' 人上报，为保护合并记录不能撤回', 40911);
    }
    if (!canWithdraw(op, h)) {
      throw new AppError(withdrawBlockReason(op, h) || '当前状态不可撤回', 40907);
    }
    const now: string = isoAfter(0);
    h.status = 'withdrawn';
    h.updated_at = now;
    mockStore.pushTimeline(hazardId, op.id, op.name, 'withdrawn', op.name + ' 撤回上报', now);
    // 清理该事件未读通知，角标同步减少
    mockStore.notifications = mockStore.notifications.filter((n: NotificationItem) =>
      !(n.hazard_id === hazardId && n.user_id === op.id && n.is_read === 0));
    if (h.assignee_id !== null && h.assignee_id !== op.id) {
      mockStore.notifications = mockStore.notifications.filter((n: NotificationItem) =>
        !(n.hazard_id === hazardId && n.user_id === h.assignee_id && n.type === 'task' && n.is_read === 0));
      mockStore.pushNotification(h.assignee_id, hazardId, 'progress',
        '您负责的 ' + h.code + '「' + h.title + '」已被上报人撤回，任务已取消，无需继续处置', now);
    }
    for (let i = 0; i < mockStore.reviews.length; i++) {
      if (mockStore.reviews[i].hazard_id === hazardId && mockStore.reviews[i].status === 'pending') {
        mockStore.reviews[i].status = 'withdrawn';
      }
    }
    return Promise.resolve(h);
  }

  requestReview(requesterId: number, hazardId: number, reason: string): Promise<ReviewItem> {
    const h: Hazard = findHazard(hazardId);
    const requester: UserInfo = findUser(requesterId);
    if (h.status === 'closed' || h.status === 'merged' || h.status === 'withdrawn' || h.status === 'pending') {
      throw new AppError('当前状态不可申请人工复核', 40911);
    }
    const review: ReviewItem = {
      id: mockStore.nextId(), hazard_id: hazardId, requested_by: requesterId,
      requester_name: requester.name, reason: reason.trim(), status: 'pending',
      decided_by: null, decider_name: '', decision_note: '', created_at: isoAfter(0), decided_at: null,
      hazard_code: h.code, hazard_title: h.title, hazard_status: h.status,
      hazard_reporter_id: h.reporter_id
    };
    mockStore.reviews.unshift(review);
    return Promise.resolve(review);
  }

  myReviewRequests(userId: number): Promise<ReviewItem[]> {
    const mine: ReviewItem[] = mockStore.reviews.filter((r: ReviewItem) => r.requested_by === userId);
    mine.sort((a: ReviewItem, b: ReviewItem) => b.id - a.id);
    return Promise.resolve(mine);
  }

  withdrawReviewRequest(userId: number, reviewId: number): Promise<ReviewItem> {
    let target: ReviewItem | null = null;
    for (let i = 0; i < mockStore.reviews.length; i++) {
      if (mockStore.reviews[i].id === reviewId) {
        target = mockStore.reviews[i];
        break;
      }
    }
    if (target === null) {
      throw new AppError('复核申请不存在', 40404);
    }
    if (target.requested_by !== userId) {
      throw new AppError('只有申请人本人可以撤回复核申请', 40310);
    }
    if (target.status !== 'pending') {
      throw new AppError('该复核已处理，不可撤回', 40910);
    }
    target.status = 'withdrawn';
    return Promise.resolve(target);
  }

  /** Mock 复核队列：仅返回当前处理人可决策的待审申请；本人发起或本人上报的申请均不出现 */
  listMockReviews(operatorId: number): Promise<ReviewItem[]> {
    const op: UserInfo = findUser(operatorId);
    const pending: ReviewItem[] = mockStore.reviews.filter((r: ReviewItem) => r.status === 'pending');
    return Promise.resolve(pending.filter((r: ReviewItem) => {
      if (r.requested_by === op.id || r.hazard_reporter_id === op.id) {
        return false;
      }
      // Mock 无启用复核员时由主管/超管兜底；存在复核员时仅复核员可处理
      const hasReviewer: boolean = mockStore.users.some((u: UserInfo) => u.is_reviewer === 1 && u.status !== 'disabled');
      return hasReviewer ? op.is_reviewer === 1 : (isManager(op) || isSuper(op));
    }));
  }

  decideReviewMock(operatorId: number, reviewId: number, approve: boolean, note: string): Promise<ReviewItem> {
    const op: UserInfo = findUser(operatorId);
    let target: ReviewItem | null = null;
    for (let i = 0; i < mockStore.reviews.length; i++) {
      if (mockStore.reviews[i].id === reviewId) {
        target = mockStore.reviews[i];
        break;
      }
    }
    if (target === null) {
      throw new AppError('复核申请不存在', 40404);
    }
    if (target.status !== 'pending') {
      throw new AppError('该复核已处理', 40020);
    }
    if (target.requested_by === op.id) {
      throw new AppError('不能处理本人提交的复核申请', 40321);
    }
    if (target.hazard_reporter_id === op.id) {
      throw new AppError('不能处理本人上报工单的复核申请', 40321);
    }
    target.status = approve ? 'approved' : 'rejected';
    target.decided_by = op.id;
    target.decider_name = op.name;
    target.decision_note = note.trim();
    target.decided_at = isoAfter(0);
    return Promise.resolve(target);
  }

  resubmitHazard(context: common.UIAbilityContext, reporterId: number, hazardId: number,
    draft: CreateHazardDraft): Promise<CreateHazardResult> {
    const h: Hazard = findHazard(hazardId);
    const reporter: UserInfo = findUser(reporterId);
    if (h.reporter_id !== reporter.id) {
      throw new AppError('只有上报人本人可以重新上报', 40309);
    }
    if (h.status !== 'returned') {
      throw new AppError('当前状态不可重新上报', 40908);
    }
    let building: Building | null = null;
    for (let i = 0; i < mockStore.buildings.length; i++) {
      if (mockStore.buildings[i].id === draft.buildingId) {
        building = mockStore.buildings[i];
      }
    }
    if (building === null) {
      throw new AppError('楼栋不存在', 40403);
    }
    const desc: string = checkDescription(draft.description);
    checkLocation(draft.locationDetail);
    checkImageCount(draft.images.length, false);
    const loc: string = draft.locationDetail.trim();
    const now: string = isoAfter(0);
    const analyzed: string[] = analyzeMock(desc);
    const category: string = analyzed[0];
    const severity: string = analyzed[1];
    h.description = desc;
    h.building_id = building.id;
    h.building_name = building.name;
    h.location_detail = loc;
    h.updated_at = now;
    this.addImages(hazardId, draft.images.length, 'before', now);
    mockStore.pushTimeline(hazardId, reporter.id, reporter.name, 'resubmitted',
      '重新上报隐患：' + desc + '（' + building.name + loc + '）', now);

    const dup: Hazard | null = findDuplicate(building.id, desc, category, hazardId);
    if (dup !== null) {
      dup.report_count = dup.report_count + 1;
      dup.updated_at = now;
      h.status = 'merged';
      h.merged_into_id = dup.id;
      h.title = dup.title;
      h.category = dup.category;
      h.severity = dup.severity;
      h.priority = effectivePriority(dup.priority, dup.severity);
      h.severity_reason = dup.severity_reason;
      h.department = dup.department;
      h.assignee_id = dup.assignee_id;
      h.assignee_name = dup.assignee_name;
      mockStore.pushTimeline(hazardId, null, 'AI 研判助手', 'merged',
        '重提内容与事件 ' + dup.code + ' 高度相似，自动合并到主事件 ' + dup.code, now);
      mockStore.pushTimeline(dup.id, reporter.id, reporter.name, 'merged',
        reporter.name + ' 重新上报了同一隐患，已合并到本事件，当前共 ' + dup.report_count + ' 人上报', now);
      mockStore.pushNotification(reporter.id, hazardId, 'merge',
        '您重新上报的隐患与事件 ' + dup.code + ' 高度相似，已合并到该事件（当前共 ' + dup.report_count + ' 人上报）', now);
      mockStore.pushNotification(dup.reporter_id, dup.id, 'merge',
        '您上报的 ' + dup.code + ' 新增 1 人上报（' + reporter.name + '），当前共 ' + dup.report_count + ' 人上报', now);
      if (dup.assignee_id !== null) {
        mockStore.pushNotification(dup.assignee_id, dup.id, 'merge',
          '您负责的 ' + dup.code + ' 新增 1 人上报，当前共 ' + dup.report_count + ' 人上报，请关注现场变化', now);
      }
      const mergedAi: AiResult = buildAiFull(h.category, h.severity, building.name, loc, desc, dup.report_count);
      const mergedResult: CreateHazardResult = {
        hazard: h, ai_result: mergedAi,
        dispatch: { rule_matched: 'duplicate → 合并至 ' + dup.code, auto: true },
        duplicate_of: dup.id
      };
      return Promise.resolve(mergedResult);
    }

    const rule: DispatchRule = matchRule(category, severity);
    const agent: UserInfo | null = this.pickAgent(rule.department);
    h.title = mockTitle(category, desc);
    h.category = category;
    h.severity = severity;
    h.priority = priorityForSeverity(severity);
    h.severity_reason = '规则引擎研判：命中「' + category + '」特征，判定为' + severityLabelText(severity) + '。';
    h.status = agent === null ? 'pending' : 'dispatched';
    h.assignee_id = agent === null ? null : agent.id;
    h.assignee_name = agent === null ? null : agent.name;
    h.department = rule.department;
    h.deadline_hours = rule.hours;
    h.deadline_at = isoAfter(rule.hours);
    mockStore.pushTimeline(hazardId, null, 'AI 研判助手', 'ai_classified',
      '重新研判为「' + categoryLabelText(category) + ' · ' + severityLabelText(severity) + '」：' + h.severity_reason, now);
    if (agent !== null) {
      mockStore.pushTimeline(hazardId, null, '自动派单引擎', 'dispatched',
        '按规则 ' + category + '/' + severity + ' → ' + rule.department + ' / ' + rule.hours.toString() +
        'h 自动派单至 ' + rule.department + ' · ' + agent.name + '，时限 ' + rule.hours.toString() + ' 小时', now);
      mockStore.pushNotification(agent.id, hazardId, 'task',
        '新任务：' + h.code + '「' + h.title + '」，' + building.name + loc + '，请在 ' +
        rule.hours.toString() + ' 小时内处置', now);
      mockStore.pushNotification(reporter.id, hazardId, 'report',
        '重新上报成功：' + h.code + '「' + h.title + '」已自动派单给 ' + rule.department + ' · ' +
        agent.name + '，时限 ' + rule.hours.toString() + ' 小时', now);
    } else {
      mockStore.pushNotification(reporter.id, hazardId, 'report',
        '重新上报成功：' + h.code + '「' + h.title + '」已受理，等待人工派单', now);
    }
    const ai: AiResult = buildAiFull(category, severity, building.name, loc, desc, h.report_count);
    const result: CreateHazardResult = {
      hazard: h, ai_result: ai,
      dispatch: { rule_matched: category + '/' + severity + ' → ' + rule.department + ' / ' +
        rule.hours.toString() + 'h', auto: true },
      duplicate_of: null
    };
    return Promise.resolve(result);
  }

  refineGuidance(operatorId: number, hazardId: number, operation: string,
    useModel: boolean): Promise<GuidanceResult> {
    // Mock 环境无模型：始终返回规则结果（source='rule'），与后端失败回退口径一致
    const h: Hazard = findHazard(hazardId);
    const lr: LastRectify = this.lastRectify(hazardId);
    return Promise.resolve(buildGuidance(h.category, lr.reject_reason, operation));
  }

  private mergeInto(dup: Hazard, desc: string, locTrim: string, draft: CreateHazardDraft,
    reporter: UserInfo, building: Building, now: string): CreateHazardResult {
    const newId: number = mockStore.nextId();
    dup.report_count = dup.report_count + 1;
    dup.updated_at = now;
    const merged: Hazard = {
      id: newId, code: 'XJ-' + mockStore.dateCode() + '-' + newId.toString(), title: dup.title,
      description: desc, category: dup.category, severity: dup.severity, severity_reason: dup.severity_reason,
      priority: effectivePriority(dup.priority, dup.severity),
      building_id: draft.buildingId, building_name: building.name, location_detail: locTrim, status: 'merged',
      reporter_id: reporter.id, reporter_name: reporter.name, assignee_id: dup.assignee_id,
      assignee_name: dup.assignee_name, department: dup.department, deadline_hours: dup.deadline_hours,
      deadline_at: dup.deadline_at, report_count: 1, merged_into_id: dup.id, ai_mode: 'fallback',
      created_at: now, updated_at: now, closed_at: null
    };
    mockStore.hazards.unshift(merged);
    this.addImages(newId, draft.images.length, 'before', now);
    const loc: string = building.name + locTrim;
    mockStore.pushTimeline(newId, reporter.id, reporter.name, 'created',
      '提交隐患上报：' + dup.title + '（' + loc + '）', now);
    mockStore.pushTimeline(newId, null, 'AI 研判助手', 'merged',
      '与事件 ' + dup.code + ' 描述高度相似，自动合并到主事件 ' + dup.code, now);
    mockStore.pushTimeline(dup.id, reporter.id, reporter.name, 'merged',
      reporter.name + ' 上报了同一隐患（' + loc + '），已合并到本事件，当前共 ' + dup.report_count + ' 人上报', now);
    mockStore.pushNotification(reporter.id, newId, 'merge',
      '您上报的隐患与事件 ' + dup.code + ' 高度相似，已合并到该事件（当前共 ' + dup.report_count + ' 人上报）', now);
    mockStore.pushNotification(dup.reporter_id, dup.id, 'merge',
      '您上报的 ' + dup.code + ' 新增 1 人上报（' + reporter.name + '），当前共 ' + dup.report_count + ' 人上报', now);
    if (dup.assignee_id !== null) {
      mockStore.pushNotification(dup.assignee_id, dup.id, 'merge',
        '您负责的 ' + dup.code + ' 新增 1 人上报，当前共 ' + dup.report_count + ' 人上报，请关注现场变化', now);
    }
    const aiMerged: AiResult = buildAiFull(merged.category, merged.severity, building.name, locTrim,
      desc, dup.report_count);
    return {
      hazard: merged, ai_result: aiMerged,
      dispatch: { rule_matched: 'duplicate → 合并至 ' + dup.code, auto: true }, duplicate_of: dup.id
    };
  }

  private addImages(hazardId: number, count: number, kind: string, now: string): void {
    for (let i = 0; i < count; i++) {
      mockStore.images.push({
        id: mockStore.nextId(), hazard_id: hazardId,
        file_path: 'mock-image/' + kind + '/' + hazardId.toString() + '/' + (i + 1).toString(),
        kind: kind, created_at: now
      });
    }
  }

  private pickAgent(department: string): UserInfo | null {
    let best: UserInfo | null = null;
    let bestLoad: number = 999999;
    for (let i = 0; i < mockStore.users.length; i++) {
      const u: UserInfo = mockStore.users[i];
      if (u.role !== 'agent' || u.dept !== department) {
        continue;
      }
      let load: number = 0;
      for (let j = 0; j < mockStore.hazards.length; j++) {
        const h: Hazard = mockStore.hazards[j];
        if (h.assignee_id === u.id &&
          (h.status === 'dispatched' || h.status === 'processing' || h.status === 'reviewing')) {
          load = load + 1;
        }
      }
      if (load < bestLoad) {
        bestLoad = load;
        best = u;
      }
    }
    return best;
  }
}
