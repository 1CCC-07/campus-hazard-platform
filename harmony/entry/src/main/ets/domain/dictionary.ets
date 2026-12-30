/**
 * 唯一字典来源：类别 7 / 等级 3 / 优先级 4 / 状态 9（8 个基础态 + 界面派生态 rejected）/ 动作 12 / 通知 10。
 * 基础键集合与 backend/app/rules.py 一致；rejected 为界面派生态（processing 且上次整改被驳回）。
 * 标签、主色、浅底、图标集中维护。
 * 页面与 Web 端只通过访问器取值，禁止再硬编码。
 */
import { UserInfo } from './models';

export class DictEntry {
  key: string;
  label: string;
  color: Resource;
  soft: Resource;
  icon: string;

  constructor(key: string, label: string, color: Resource, soft: Resource, icon: string) {
    this.key = key;
    this.label = label;
    this.color = color;
    this.soft = soft;
    this.icon = icon;
  }
}

export const CATEGORIES: DictEntry[] = [
  new DictEntry('fire', '消防', $r('app.color.high'), $r('app.color.high_soft'), '🔥'),
  new DictEntry('electric', '用电', $r('app.color.medium'), $r('app.color.medium_soft'), '⚡'),
  new DictEntry('facility', '设施', $r('app.color.primary'), $r('app.color.primary_soft'), '🧰'),
  new DictEntry('environment', '环境卫生', $r('app.color.low'), $r('app.color.low_soft'), '🧹'),
  new DictEntry('lab', '实验室', $r('app.color.high'), $r('app.color.high_soft'), '🧪'),
  new DictEntry('traffic', '道路通行', $r('app.color.primary'), $r('app.color.primary_soft'), '🚧'),
  new DictEntry('other', '其他', $r('app.color.text3'), $r('app.color.fill'), '❖')
];

export const SEVERITIES: DictEntry[] = [
  new DictEntry('high', '高危', $r('app.color.high'), $r('app.color.high_soft'), '●'),
  new DictEntry('medium', '中危', $r('app.color.medium'), $r('app.color.medium_soft'), '●'),
  new DictEntry('low', '低危', $r('app.color.low'), $r('app.color.low_soft'), '●')
];

/** 事件优先级（与 backend/app/rules.py::PRIORITY_LABELS 一致；主管/管理员可调） */
export const PRIORITIES: DictEntry[] = [
  new DictEntry('urgent', '紧急', $r('app.color.high'), $r('app.color.high_soft'), '!'),
  new DictEntry('high', '高', $r('app.color.medium'), $r('app.color.medium_soft'), '▲'),
  new DictEntry('normal', '普通', $r('app.color.primary'), $r('app.color.primary_soft'), '●'),
  new DictEntry('low', '低', $r('app.color.text3'), $r('app.color.fill'), '○')
];

/** 优先级取值顺序（调整优先级胶囊行使用） */
export const PRIORITY_KEYS: string[] = ['urgent', 'high', 'normal', 'low'];

export const STATUSES: DictEntry[] = [
  new DictEntry('pending', '待派单', $r('app.color.text3'), $r('app.color.fill'), '○'),
  new DictEntry('dispatched', '已派单', $r('app.color.primary'), $r('app.color.primary_soft'), '◉'),
  new DictEntry('processing', '处理中', $r('app.color.medium'), $r('app.color.medium_soft'), '◔'),
  new DictEntry('rejected', '已驳回', $r('app.color.high'), $r('app.color.high_soft'), '!'),
  new DictEntry('reviewing', '待验收', $r('app.color.primary'), $r('app.color.primary_soft'), '◍'),
  new DictEntry('closed', '已归档', $r('app.color.low'), $r('app.color.low_soft'), '✓'),
  new DictEntry('merged', '已合并', $r('app.color.text3'), $r('app.color.fill'), '⧉'),
  new DictEntry('returned', '已退回', $r('app.color.high'), $r('app.color.high_soft'), '↩'),
  new DictEntry('withdrawn', '已撤回', $r('app.color.text3'), $r('app.color.fill'), '⊘')
];

export const ACTIONS: DictEntry[] = [
  new DictEntry('created', '上报', $r('app.color.text3'), $r('app.color.fill'), '●'),
  new DictEntry('ai_classified', 'AI 研判', $r('app.color.primary'), $r('app.color.primary_soft'), '●'),
  new DictEntry('merged', '合并上报', $r('app.color.text3'), $r('app.color.fill'), '●'),
  new DictEntry('dispatched', '派单', $r('app.color.primary'), $r('app.color.primary_soft'), '●'),
  new DictEntry('accepted', '接单', $r('app.color.medium'), $r('app.color.medium_soft'), '●'),
  new DictEntry('submitted', '提交整改', $r('app.color.low'), $r('app.color.low_soft'), '●'),
  new DictEntry('rejected', '验收驳回', $r('app.color.high'), $r('app.color.high_soft'), '●'),
  new DictEntry('closed', '验收归档', $r('app.color.low'), $r('app.color.low_soft'), '●'),
  new DictEntry('comment', '补充说明', $r('app.color.primary'), $r('app.color.primary_soft'), '●'),
  new DictEntry('returned', '退回补充', $r('app.color.high'), $r('app.color.high_soft'), '●'),
  new DictEntry('withdrawn', '撤回上报', $r('app.color.text3'), $r('app.color.fill'), '●'),
  new DictEntry('resubmitted', '重新上报', $r('app.color.primary'), $r('app.color.primary_soft'), '●')
];

export const NOTIFY_TYPES: DictEntry[] = [
  new DictEntry('task', '任务派发', $r('app.color.primary'), $r('app.color.primary_soft'), '⚑'),
  new DictEntry('merge', '上报合并', $r('app.color.primary'), $r('app.color.primary_soft'), '❐'),
  new DictEntry('report', '上报成功', $r('app.color.low'), $r('app.color.low_soft'), '✓'),
  new DictEntry('progress', '处置进展', $r('app.color.medium'), $r('app.color.medium_soft'), '◔'),
  new DictEntry('closed', '验收归档', $r('app.color.low'), $r('app.color.low_soft'), '✔'),
  new DictEntry('rejected', '验收驳回', $r('app.color.high'), $r('app.color.high_soft'), '!'),
  new DictEntry('review', '待验收', $r('app.color.primary'), $r('app.color.primary_soft'), '◉'),
  new DictEntry('alert', '风险预警', $r('app.color.high'), $r('app.color.high_soft'), '!'),
  new DictEntry('comment', '补充说明', $r('app.color.primary'), $r('app.color.primary_soft'), '●'),
  new DictEntry('returned', '退回补充', $r('app.color.high'), $r('app.color.high_soft'), '↩')
];

function find(list: DictEntry[], key: string): DictEntry | null {
  for (let i = 0; i < list.length; i++) {
    if (list[i].key === key) {
      return list[i];
    }
  }
  return null;
}

function label(list: DictEntry[], key: string, fallback: string): string {
  const e: DictEntry | null = find(list, key);
  return e !== null ? e.label : fallback;
}

function color(list: DictEntry[], key: string, fallback: Resource): Resource {
  const e: DictEntry | null = find(list, key);
  return e !== null ? e.color : fallback;
}

function soft(list: DictEntry[], key: string, fallback: Resource): Resource {
  const e: DictEntry | null = find(list, key);
  return e !== null ? e.soft : fallback;
}

function icon(list: DictEntry[], key: string, fallback: string): string {
  const e: DictEntry | null = find(list, key);
  return e !== null ? e.icon : fallback;
}

// ---------------- 访问器 ----------------
export function categoryLabel(key: string): string {
  return label(CATEGORIES, key, '其他');
}

export function categoryColor(key: string): Resource {
  return color(CATEGORIES, key, $r('app.color.text3'));
}

export function categorySoft(key: string): Resource {
  return soft(CATEGORIES, key, $r('app.color.fill'));
}

export function categoryIcon(key: string): string {
  return icon(CATEGORIES, key, '❖');
}

export function severityLabel(key: string): string {
  return label(SEVERITIES, key, key);
}

export function severityColor(key: string): Resource {
  return color(SEVERITIES, key, $r('app.color.text3'));
}

export function severitySoft(key: string): Resource {
  return soft(SEVERITIES, key, $r('app.color.fill'));
}

export function severityIcon(key: string): string {
  return icon(SEVERITIES, key, '●');
}

export function priorityLabel(key: string): string {
  return label(PRIORITIES, key, '普通');
}

export function priorityColor(key: string): Resource {
  return color(PRIORITIES, key, $r('app.color.primary'));
}

export function prioritySoft(key: string): Resource {
  return soft(PRIORITIES, key, $r('app.color.primary_soft'));
}

export function priorityIcon(key: string): string {
  return icon(PRIORITIES, key, '●');
}

/** 严重度 → 初始优先级（high→urgent、medium→high、low→normal），与后端 rules.initial_priority 一致 */
export function priorityForSeverity(severity: string): string {
  if (severity === 'high') {
    return 'urgent';
  }
  if (severity === 'medium') {
    return 'high';
  }
  return 'normal';
}

/** 解析事件优先级：priority 缺失或取值未知时按 severity 推导，保证界面不空白 */
export function effectivePriority(priority: string | null | undefined, severity: string): string {
  if (priority !== undefined && priority !== null && priority.length > 0 &&
    find(PRIORITIES, priority) !== null) {
    return priority;
  }
  return priorityForSeverity(severity);
}

export function statusLabel(key: string): string {
  return label(STATUSES, key, key);
}

export function statusColor(key: string): Resource {
  return color(STATUSES, key, $r('app.color.text3'));
}

export function statusSoft(key: string): Resource {
  return soft(STATUSES, key, $r('app.color.fill'));
}

export function statusIcon(key: string): string {
  return icon(STATUSES, key, '○');
}

export function actionLabel(key: string): string {
  return label(ACTIONS, key, key);
}

export function actionColor(key: string): Resource {
  return color(ACTIONS, key, $r('app.color.primary'));
}

export function actionSoft(key: string): Resource {
  return soft(ACTIONS, key, $r('app.color.primary_soft'));
}

export function actionIcon(key: string): string {
  return icon(ACTIONS, key, '●');
}

export function notifyLabel(key: string): string {
  return label(NOTIFY_TYPES, key, '通知');
}

export function notifyColor(key: string): Resource {
  return color(NOTIFY_TYPES, key, $r('app.color.text3'));
}

export function notifySoft(key: string): Resource {
  return soft(NOTIFY_TYPES, key, $r('app.color.fill'));
}

export function notifyIcon(key: string): string {
  return icon(NOTIFY_TYPES, key, '●');
}

export function roleLabel(role: string): string {
  if (role === 'agent') {
    return '处置人';
  }
  if (role === 'admin') {
    return '管理员';
  }
  return '上报人';
}

/** 账号细分角色（超管 / 主管 / 复核员 / 处置人 / 上报人），用于界面身份展示 */
export function accountRoleLabel(user: UserInfo): string {
  if (user.is_super === 1) {
    return '管理员';
  }
  if (user.is_supervisor === 1) {
    return '主管';
  }
  if (user.is_reviewer === 1) {
    return '复核员';
  }
  if (user.role === 'admin') {
    return '管理员';
  }
  if (user.role === 'agent') {
    return '处置人';
  }
  return '上报人';
}

/** 风险四级标签（用于 RiskTag） */
export function riskLabel(level: string): string {
  if (level === 'critical') {
    return '重大风险';
  }
  if (level === 'major') {
    return '较大风险';
  }
  if (level === 'general') {
    return '一般风险';
  }
  return '低风险';
}

export function riskColor(level: string): Resource {
  if (level === 'critical') {
    return $r('app.color.high');
  }
  if (level === 'major') {
    return $r('app.color.medium');
  }
  if (level === 'general') {
    return $r('app.color.primary');
  }
  return $r('app.color.low');
}

export function riskSoft(level: string): Resource {
  if (level === 'critical') {
    return $r('app.color.high_soft');
  }
  if (level === 'major') {
    return $r('app.color.medium_soft');
  }
  if (level === 'general') {
    return $r('app.color.primary_soft');
  }
  return $r('app.color.low_soft');
}
