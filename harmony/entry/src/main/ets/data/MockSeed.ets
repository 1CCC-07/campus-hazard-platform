/**
 * Mock 内存存储：种子数据（11 用户 / 10 楼栋 / 8 事件 / 图片 / 时间轴 / 8 通知）。
 * 仅用于 Config.USE_MOCK 演示模式，账号与楼栋选自公开示例。
 */
import {
  Building, Hazard, HazardImage, NotificationItem, ReviewItem, TimelineEvent, UserInfo
} from '../domain/models';

export function pad2(n: number): string {
  return n < 10 ? '0' + n.toString() : n.toString();
}

function isoAgo(hoursAgo: number): string {
  const t: number = Date.now() - Math.round(hoursAgo * 3600 * 1000);
  const d: Date = new Date(t);
  return d.getFullYear().toString() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + 'T' +
    pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds()) + '+08:00';
}

export function isoAfter(hoursAfter: number): string {
  return isoAgo(-hoursAfter);
}

class MockStore {
  users: UserInfo[] = [
    { id: 1, username: 'reporter01', name: '上报员01', role: 'reporter', dept: '计算机学院' },
    { id: 2, username: 'reporter02', name: '上报员02', role: 'reporter', dept: '外国语学院' },
    { id: 3, username: 'reporter03', name: '上报员03', role: 'reporter', dept: '化学与材料学院' },
    { id: 4, username: 'admin', name: '管理员04', role: 'admin', dept: '学校办公室', is_super: 1 },
    { id: 6, username: 'agent06', name: '处置员06', role: 'agent', dept: '保卫处' },
    { id: 7, username: 'agent07', name: '处置员07', role: 'agent', dept: '后勤保障部' },
    { id: 8, username: 'agent08', name: '处置员08', role: 'agent', dept: '物业服务中心' },
    { id: 9, username: 'agent09', name: '处置员09', role: 'agent', dept: '实验室管理中心' },
    { id: 10, username: 'agent10', name: '处置员10', role: 'agent', dept: '保卫处' },
    { id: 20, username: 'supervisor20', name: '主管20', role: 'admin', dept: '保卫处', is_supervisor: 1 },
    { id: 22, username: 'reviewer22', name: '复核员22', role: 'admin', dept: '安全管理委员会', is_reviewer: 1 }
  ];

  buildings: Building[] = [
    { id: 1, name: '1教学楼', map_x: 57.3, map_y: 14.0, description: '公共基础课教学楼' },
    { id: 2, name: '2教学楼', map_x: 70.9, map_y: 14.0, description: '专业课教学楼' },
    { id: 3, name: '图书馆', map_x: 57.3, map_y: 57.0, description: '阅览区与自习区' },
    { id: 4, name: '3实验楼', map_x: 57.3, map_y: 36.4, description: '化学、材料类实验室' },
    { id: 5, name: '2实验楼', map_x: 70.9, map_y: 29.2, description: '生物、物理实验室' },
    { id: 6, name: '1宿', map_x: 8.2, map_y: 14.4, description: '本科生宿舍' },
    { id: 7, name: '2宿', map_x: 16.0, map_y: 14.4, description: '研究生宿舍' },
    { id: 8, name: '第一食堂', map_x: 57.3, map_y: 65.6, description: '综合食堂' },
    { id: 9, name: '体育馆', map_x: 33.9, map_y: 83.9, description: '综合体育馆' },
    { id: 10, name: '行政楼', map_x: 84.5, map_y: 83.4, description: '行政办公与会议中心' }
  ];

  hazards: Hazard[] = [];
  images: HazardImage[] = [];
  notifications: NotificationItem[] = [];
  timelines: Map<number, TimelineEvent[]> = new Map<number, TimelineEvent[]>();
  reviews: ReviewItem[] = [];
  seq: number = 100;

  constructor() {
    this.seedHazards();
    this.seedImages();
    this.seedNotifications();
    this.seedTimelines();
  }

  nextId(): number {
    this.seq = this.seq + 1;
    return this.seq;
  }

  dateCode(): string {
    const d: Date = new Date();
    return d.getFullYear().toString() + pad2(d.getMonth() + 1) + pad2(d.getDate());
  }

  pushTimeline(hazardId: number, actorId: number | null, actorName: string, action: string,
    content: string, createdAt: string): TimelineEvent {
    const ev: TimelineEvent = {
      id: this.nextId(), hazard_id: hazardId, actor_id: actorId, actor_name: actorName,
      action: action, content: content, payload_json: null, created_at: createdAt
    };
    const list: TimelineEvent[] | undefined = this.timelines.get(hazardId);
    if (list === undefined) {
      this.timelines.set(hazardId, [ev]);
    } else {
      list.push(ev);
    }
    return ev;
  }

  pushNotification(userId: number, hazardId: number, ntype: string, content: string, createdAt: string): void {
    const item: NotificationItem = {
      id: this.nextId(), user_id: userId, hazard_id: hazardId, type: ntype,
      content: content, is_read: 0, created_at: createdAt
    };
    this.notifications.unshift(item);
  }

  private seedHazards(): void {
    this.hazards = [
      {
        id: 1, code: 'XJ-MOCK-0001', title: '消防通道被杂物堵塞',
        description: '3实验楼二楼东侧楼梯口堆放了很多纸箱和杂物，几乎占了一半的通道，走路要侧身。',
        category: 'fire', severity: 'high', severity_reason: '楼梯间堆放大量纸箱与杂物，通道宽度不足，影响紧急疏散。',
        priority: 'urgent',
        building_id: 4, building_name: '3实验楼', location_detail: '二楼东侧楼梯口', status: 'dispatched',
        reporter_id: 1, reporter_name: '上报员01', assignee_id: 6, assignee_name: '处置员06', department: '保卫处',
        deadline_hours: 2, deadline_at: isoAgo(1), report_count: 2, merged_into_id: null, ai_mode: 'fallback',
        created_at: isoAgo(3), updated_at: isoAgo(2), closed_at: null
      },
      {
        id: 2, code: 'XJ-MOCK-0002', title: '消防通道被杂物堵塞',
        description: '3实验楼二楼东侧楼梯口还是堆着很多纸箱，通道被堵，走路要侧身。',
        category: 'fire', severity: 'high', severity_reason: '与主事件描述高度相似。',
        priority: 'urgent',
        building_id: 4, building_name: '3实验楼', location_detail: '二楼东侧楼梯口', status: 'merged',
        reporter_id: 2, reporter_name: '上报员02', assignee_id: 6, assignee_name: '处置员06', department: '保卫处',
        deadline_hours: 2, deadline_at: isoAgo(1), report_count: 1, merged_into_id: 1, ai_mode: 'fallback',
        created_at: isoAgo(2), updated_at: isoAgo(2), closed_at: null
      },
      {
        id: 3, code: 'XJ-MOCK-0003', title: '地面积水湿滑',
        description: '第一食堂一楼后厨门口地面有积水，比较湿滑，同学端餐盘经过时差点滑倒。',
        category: 'environment', severity: 'medium', severity_reason: '积水导致地面湿滑，用餐高峰易发生滑倒。',
        priority: 'high',
        building_id: 8, building_name: '第一食堂', location_detail: '一楼后厨门口', status: 'reviewing',
        reporter_id: 2, reporter_name: '上报员02', assignee_id: 8, assignee_name: '处置员08', department: '物业服务中心',
        deadline_hours: 12, deadline_at: isoAfter(7), report_count: 1, merged_into_id: null, ai_mode: 'fallback',
        created_at: isoAgo(5), updated_at: isoAgo(1), closed_at: null
      },
      {
        id: 4, code: 'XJ-MOCK-0004', title: '应急指示灯不亮',
        description: '1宿三楼东侧走廊的应急指示灯不亮，灯管还一直闪烁，晚上看不清路。',
        category: 'electric', severity: 'medium', severity_reason: '应急照明失效，存在夜间疏散风险。',
        priority: 'high',
        building_id: 6, building_name: '1宿', location_detail: '三楼东侧走廊', status: 'processing',
        reporter_id: 3, reporter_name: '上报员03', assignee_id: 7, assignee_name: '处置员07', department: '后勤保障部',
        deadline_hours: 8, deadline_at: isoAfter(4), report_count: 1, merged_into_id: null, ai_mode: 'fallback',
        created_at: isoAgo(4), updated_at: isoAgo(2), closed_at: null
      },
      {
        id: 5, code: 'XJ-MOCK-0005', title: '连廊护栏松动',
        description: '2教学楼二楼连廊的护栏有几处松动，用手推能晃动，学生课间经过有安全隐患。',
        category: 'facility', severity: 'medium', severity_reason: '护栏松动，存在坠落风险。',
        priority: 'high',
        building_id: 2, building_name: '2教学楼', location_detail: '二楼连廊', status: 'dispatched',
        reporter_id: 1, reporter_name: '上报员01', assignee_id: 8, assignee_name: '处置员08', department: '物业服务中心',
        deadline_hours: 24, deadline_at: isoAfter(21.5), report_count: 1, merged_into_id: null, ai_mode: 'fallback',
        created_at: isoAgo(2.5), updated_at: isoAgo(2.5), closed_at: null
      },
      {
        id: 6, code: 'XJ-MOCK-0006', title: '看台座椅螺丝松动',
        description: '体育馆看台第三排有几个座椅的螺丝松了，坐上去会晃动。',
        category: 'other', severity: 'low', severity_reason: '描述信息有限，暂归类为其他·低危，待人工复核。',
        priority: 'normal',
        building_id: 9, building_name: '体育馆', location_detail: '看台第三排', status: 'pending',
        reporter_id: 3, reporter_name: '上报员03', assignee_id: null, assignee_name: null, department: '学校办公室',
        deadline_hours: 24, deadline_at: isoAfter(23), report_count: 1, merged_into_id: null, ai_mode: 'fallback',
        created_at: isoAgo(1), updated_at: isoAgo(1), closed_at: null
      },
      {
        id: 7, code: 'XJ-MOCK-0007', title: '实验室试剂倾倒泄漏',
        description: '2实验楼四楼 409 实验室通风橱里有一瓶试剂倒了，闻起来很刺鼻，已通知实验室负责人。',
        category: 'lab', severity: 'high', severity_reason: '化学品泄漏，存在灼伤与中毒风险。',
        priority: 'urgent',
        building_id: 5, building_name: '2实验楼', location_detail: '四楼 409 实验室', status: 'closed',
        reporter_id: 3, reporter_name: '上报员03', assignee_id: 9, assignee_name: '处置员09', department: '实验室管理中心',
        deadline_hours: 2, deadline_at: isoAgo(24), report_count: 1, merged_into_id: null, ai_mode: 'fallback',
        created_at: isoAgo(26), updated_at: isoAgo(24), closed_at: isoAgo(24)
      },
      {
        id: 8, code: 'XJ-MOCK-0008', title: '校园路灯不亮',
        description: '图书馆西侧小路的路灯不亮了，晚上下课经过这一段路很黑。',
        category: 'traffic', severity: 'medium', severity_reason: '夜间道路照明缺失，存在通行风险。',
        priority: 'high',
        building_id: 3, building_name: '图书馆', location_detail: '西侧小路', status: 'dispatched',
        reporter_id: 1, reporter_name: '上报员01', assignee_id: 10, assignee_name: '处置员10', department: '保卫处',
        deadline_hours: 6, deadline_at: isoAfter(5), report_count: 1, merged_into_id: null, ai_mode: 'fallback',
        created_at: isoAgo(0.6), updated_at: isoAgo(0.6), closed_at: null
      }
    ];
  }

  private seedImages(): void {
    this.images = [
      { id: 1, hazard_id: 1, file_path: 'mock-image/before/1/1', kind: 'before', created_at: isoAgo(3) },
      { id: 2, hazard_id: 1, file_path: 'mock-image/before/1/2', kind: 'before', created_at: isoAgo(2) },
      { id: 3, hazard_id: 2, file_path: 'mock-image/before/2/1', kind: 'before', created_at: isoAgo(2) },
      { id: 4, hazard_id: 3, file_path: 'mock-image/before/3/1', kind: 'before', created_at: isoAgo(5) },
      { id: 5, hazard_id: 3, file_path: 'mock-image/after/3/1', kind: 'after', created_at: isoAgo(1) },
      { id: 6, hazard_id: 3, file_path: 'mock-image/after/3/2', kind: 'after', created_at: isoAgo(1) },
      { id: 7, hazard_id: 4, file_path: 'mock-image/before/4/1', kind: 'before', created_at: isoAgo(4) },
      { id: 8, hazard_id: 5, file_path: 'mock-image/before/5/1', kind: 'before', created_at: isoAgo(2.5) },
      { id: 9, hazard_id: 6, file_path: 'mock-image/before/6/1', kind: 'before', created_at: isoAgo(1) },
      { id: 10, hazard_id: 7, file_path: 'mock-image/before/7/1', kind: 'before', created_at: isoAgo(26) },
      { id: 11, hazard_id: 7, file_path: 'mock-image/after/7/1', kind: 'after', created_at: isoAgo(24) },
      { id: 12, hazard_id: 8, file_path: 'mock-image/before/8/1', kind: 'before', created_at: isoAgo(0.6) }
    ];
  }

  private seedNotifications(): void {
    this.notifications = [
      { id: 1, user_id: 6, hazard_id: 1, type: 'task', content: '新任务：XJ-MOCK-0001「消防通道被杂物堵塞」，3实验楼二楼东侧楼梯口，请在 2 小时内处置', is_read: 0, created_at: isoAgo(3) },
      { id: 2, user_id: 1, hazard_id: 1, type: 'merge', content: '您上报的 XJ-MOCK-0001 新增 1 人上报（上报员02），当前共 2 人上报', is_read: 0, created_at: isoAgo(2) },
      { id: 3, user_id: 1, hazard_id: 5, type: 'report', content: '上报成功：XJ-MOCK-0005「连廊护栏松动」已自动派单给 物业服务中心 · 处置员08，时限 24 小时', is_read: 1, created_at: isoAgo(2.5) },
      { id: 4, user_id: 8, hazard_id: 3, type: 'progress', content: 'XJ-MOCK-0003「地面积水湿滑」处置人已提交整改，请等待验收', is_read: 0, created_at: isoAgo(1) },
      { id: 5, user_id: 7, hazard_id: 4, type: 'task', content: '新任务：XJ-MOCK-0004「应急指示灯不亮」，1宿三楼东侧走廊，请在 8 小时内处置', is_read: 0, created_at: isoAgo(4) },
      { id: 6, user_id: 3, hazard_id: 7, type: 'report', content: '上报成功：XJ-MOCK-0007「实验室试剂倾倒泄漏」已自动派单给 实验室管理中心 · 处置员09，时限 2 小时', is_read: 1, created_at: isoAgo(26) },
      { id: 7, user_id: 3, hazard_id: 6, type: 'report', content: '上报成功：XJ-MOCK-0006「看台座椅螺丝松动」已受理，等待人工派单', is_read: 0, created_at: isoAgo(1) },
      { id: 8, user_id: 10, hazard_id: 8, type: 'task', content: '新任务：XJ-MOCK-0008「校园路灯不亮」，图书馆西侧小路，请在 6 小时内处置', is_read: 0, created_at: isoAgo(0.6) }
    ];
  }

  private seedTimelines(): void {
    this.pushTimeline(1, 1, '上报员01', 'created', '提交隐患上报：消防通道被杂物堵塞（3实验楼二楼东侧楼梯口）', isoAgo(3));
    this.pushTimeline(1, null, 'AI 研判助手', 'ai_classified', '研判为「消防 · 高危」：楼梯间堆放纸箱杂物，通道被占用，影响紧急疏散。', isoAgo(3));
    this.pushTimeline(1, null, '自动派单引擎', 'dispatched', '按规则 fire/high → 保卫处 / 2h 自动派单至 保卫处 · 处置员06，时限 2 小时', isoAgo(3));
    this.pushTimeline(1, 2, '上报员02', 'merged', '上报员02 上报了同一隐患（3实验楼二楼东侧楼梯口），已合并到本事件，当前共 2 人上报', isoAgo(2));

    this.pushTimeline(2, 2, '上报员02', 'created', '提交隐患上报：消防通道被杂物堵塞（3实验楼二楼东侧楼梯口）', isoAgo(2));
    this.pushTimeline(2, null, 'AI 研判助手', 'merged', '与事件 XJ-MOCK-0001 描述高度相似，自动合并到主事件 XJ-MOCK-0001', isoAgo(2));

    this.pushTimeline(3, 2, '上报员02', 'created', '提交隐患上报：地面积水湿滑（第一食堂一楼后厨门口）', isoAgo(5));
    this.pushTimeline(3, null, 'AI 研判助手', 'ai_classified', '研判为「环境卫生 · 中危」：地面积水导致湿滑，用餐高峰易发生滑倒。', isoAgo(5));
    this.pushTimeline(3, null, '自动派单引擎', 'dispatched', '按规则 environment/medium → 物业服务中心 / 12h 自动派单至 物业服务中心 · 处置员08，时限 12 小时', isoAgo(5));
    this.pushTimeline(3, 8, '处置员08', 'accepted', '处置员08 已接单，开始处理', isoAgo(4));
    this.pushTimeline(3, 8, '处置员08', 'submitted', '提交整改：已放置防滑警示牌，清理积水并排查后厨排水管渗漏点，地面恢复干燥。（附 2 张整改后照片）', isoAgo(1));

    this.pushTimeline(4, 3, '上报员03', 'created', '提交隐患上报：应急指示灯不亮（1宿三楼东侧走廊）', isoAgo(4));
    this.pushTimeline(4, null, 'AI 研判助手', 'ai_classified', '研判为「用电 · 中危」：应急照明失效，灯管闪烁可能存在线路接触不良。', isoAgo(4));
    this.pushTimeline(4, null, '自动派单引擎', 'dispatched', '按规则 electric/medium → 后勤保障部 / 8h 自动派单至 后勤保障部 · 处置员07，时限 8 小时', isoAgo(4));
    this.pushTimeline(4, 7, '处置员07', 'accepted', '处置员07 已接单，开始处理', isoAgo(2));

    this.pushTimeline(5, 1, '上报员01', 'created', '提交隐患上报：连廊护栏松动（2教学楼二楼连廊）', isoAgo(2.5));
    this.pushTimeline(5, null, 'AI 研判助手', 'ai_classified', '研判为「设施 · 中危」：护栏松动存在坠落风险。', isoAgo(2.5));
    this.pushTimeline(5, null, '自动派单引擎', 'dispatched', '按规则 facility/medium → 物业服务中心 / 24h 自动派单至 物业服务中心 · 处置员08，时限 24 小时', isoAgo(2.5));

    this.pushTimeline(6, 3, '上报员03', 'created', '提交隐患上报：看台座椅螺丝松动（体育馆看台第三排）', isoAgo(1));
    this.pushTimeline(6, null, 'AI 研判助手', 'ai_classified', '研判为「其他 · 低危」：描述信息有限，暂归类为其他·低危，待人工复核。', isoAgo(1));
    this.pushTimeline(6, null, '自动派单引擎', 'dispatched', '按规则 other/low → 学校办公室 / 24h，当前部门无可用处置人，进入待派单队列', isoAgo(1));

    this.pushTimeline(7, 3, '上报员03', 'created', '提交隐患上报：实验室试剂倾倒泄漏（2实验楼四楼 409 实验室）', isoAgo(26));
    this.pushTimeline(7, null, 'AI 研判助手', 'ai_classified', '研判为「实验室 · 高危」：化学品泄漏，存在灼伤与中毒风险。', isoAgo(26));
    this.pushTimeline(7, null, '自动派单引擎', 'dispatched', '按规则 lab/high → 实验室管理中心 / 2h 自动派单至 实验室管理中心 · 处置员09，时限 2 小时', isoAgo(26));
    this.pushTimeline(7, 9, '处置员09', 'accepted', '处置员09 已接单，开始处理', isoAgo(25.5));
    this.pushTimeline(7, 9, '处置员09', 'submitted', '提交整改：已按危化品处置流程完成吸附清理与通风，试剂瓶已转移至专用回收桶。（附 1 张整改后照片）', isoAgo(24.5));
    this.pushTimeline(7, 4, '管理员04', 'closed', '验收通过：现场已无刺激性气味，处置规范，事件归档。', isoAgo(24));

    this.pushTimeline(8, 1, '上报员01', 'created', '提交隐患上报：校园路灯不亮（图书馆西侧小路）', isoAgo(0.6));
    this.pushTimeline(8, null, 'AI 研判助手', 'ai_classified', '研判为「道路通行 · 中危」：夜间照明缺失，存在通行风险。', isoAgo(0.6));
    this.pushTimeline(8, null, '自动派单引擎', 'dispatched', '按规则 traffic/medium → 保卫处 / 6h 自动派单至 保卫处 · 处置员10，时限 6 小时', isoAgo(0.6));
  }
}

export const mockStore: MockStore = new MockStore();
