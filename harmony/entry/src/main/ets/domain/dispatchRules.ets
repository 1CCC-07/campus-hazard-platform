/**
 * 自动派单规则表：21 组 (category, severity) -> (责任部门, 时限小时)。
 * 与 backend/app/rules.py 的 DISPATCH_RULES 一一对应；确定性命中，同一键永远同样结论。
 */
import { Hazard, UserInfo } from './models';

export class DispatchRule {
  category: string;
  severity: string;
  department: string;
  hours: number;

  constructor(category: string, severity: string, department: string, hours: number) {
    this.category = category;
    this.severity = severity;
    this.department = department;
    this.hours = hours;
  }
}

export const DISPATCH_RULES: DispatchRule[] = [
  new DispatchRule('fire', 'high', '保卫处', 2),
  new DispatchRule('fire', 'medium', '保卫处', 4),
  new DispatchRule('fire', 'low', '保卫处', 8),
  new DispatchRule('electric', 'high', '后勤保障部', 4),
  new DispatchRule('electric', 'medium', '后勤保障部', 8),
  new DispatchRule('electric', 'low', '后勤保障部', 24),
  new DispatchRule('facility', 'high', '物业服务中心', 8),
  new DispatchRule('facility', 'medium', '物业服务中心', 24),
  new DispatchRule('facility', 'low', '物业服务中心', 48),
  new DispatchRule('environment', 'high', '物业服务中心', 4),
  new DispatchRule('environment', 'medium', '物业服务中心', 12),
  new DispatchRule('environment', 'low', '物业服务中心', 24),
  new DispatchRule('lab', 'high', '实验室管理中心', 2),
  new DispatchRule('lab', 'medium', '实验室管理中心', 8),
  new DispatchRule('lab', 'low', '实验室管理中心', 24),
  new DispatchRule('traffic', 'high', '保卫处', 2),
  new DispatchRule('traffic', 'medium', '保卫处', 6),
  new DispatchRule('traffic', 'low', '保卫处', 24),
  new DispatchRule('other', 'high', '学校办公室', 4),
  new DispatchRule('other', 'medium', '学校办公室', 12),
  new DispatchRule('other', 'low', '学校办公室', 24)
];

/** 命中规则；未知键回退 学校办公室 / 24h */
export function matchRule(category: string, severity: string): DispatchRule {
  for (let i = 0; i < DISPATCH_RULES.length; i++) {
    const r: DispatchRule = DISPATCH_RULES[i];
    if (r.category === category && r.severity === severity) {
      return r;
    }
  }
  return new DispatchRule(category, severity, '学校办公室', 24);
}

/** 规则文案，形如 'fire/high → 保卫处 / 2h' */
export function ruleText(category: string, severity: string): string {
  const r: DispatchRule = matchRule(category, severity);
  return category + '/' + severity + ' → ' + r.department + ' / ' + r.hours.toString() + 'h';
}

/** 指定处置人的在办负载（dispatched / processing / reviewing） */
export function loadOf(hazards: Hazard[], assigneeId: number): number {
  let load: number = 0;
  for (let i = 0; i < hazards.length; i++) {
    const h: Hazard = hazards[i];
    if (h.assignee_id === assigneeId &&
      (h.status === 'dispatched' || h.status === 'processing' || h.status === 'reviewing')) {
      load = load + 1;
    }
  }
  return load;
}

export class CandidateLoad {
  user: UserInfo;
  load: number;

  constructor(user: UserInfo, load: number) {
    this.user = user;
    this.load = load;
  }
}

/** 按负载升序、id 升序返回部门内候选（供建议分配使用） */
export function pickCandidates(agents: UserInfo[], hazards: Hazard[], department: string): CandidateLoad[] {
  const out: CandidateLoad[] = [];
  for (let i = 0; i < agents.length; i++) {
    const a: UserInfo = agents[i];
    if (a.role === 'agent' && a.dept === department) {
      out.push(new CandidateLoad(a, loadOf(hazards, a.id)));
    }
  }
  out.sort((x: CandidateLoad, y: CandidateLoad) => {
    if (x.load !== y.load) {
      return x.load - y.load;
    }
    return x.user.id - y.user.id;
  });
  return out;
}
