/**
 * 建议分配：责任部门与时限由派单规则表决定；处置人取部门内在办负载最小者（并列取 id 小）。
 * 无可用处置人时返回 assignee_id=null 并给出人工派单提示。
 */
import { AssignmentRecommendation, Hazard, RecommendationAlt, UserInfo } from './models';
import { CandidateLoad, matchRule, pickCandidates, ruleText } from './dispatchRules';

function candidateDepartments(agents: UserInfo[], exclude: string): string[] {
  const out: string[] = [];
  for (let i = 0; i < agents.length; i++) {
    const a: UserInfo = agents[i];
    if (a.role === 'agent' && a.dept !== exclude && out.indexOf(a.dept) < 0) {
      out.push(a.dept);
    }
  }
  return out;
}

export function buildRecommendation(category: string, severity: string, agents: UserInfo[],
  hazards: Hazard[]): AssignmentRecommendation {
  const rule = matchRule(category, severity);
  const candidates: CandidateLoad[] = pickCandidates(agents, hazards, rule.department);
  const rulePart: string = '规则命中 ' + ruleText(category, severity);

  if (candidates.length === 0) {
    const depts: string[] = candidateDepartments(agents, rule.department);
    const deptHint: string = depts.length > 0 ? depts.join('、') : '其他部门';
    return {
      department: rule.department,
      assignee_id: null,
      assignee_name: null,
      deadline_hours: rule.hours,
      rule: ruleText(category, severity),
      rationale: rulePart + '；该部门暂无可用处置人，建议人工派单（候选部门：' + deptHint + '）',
      alternatives: []
    };
  }

  const best: CandidateLoad = candidates[0];
  const alternatives: RecommendationAlt[] = [];
  for (let i = 1; i < candidates.length; i++) {
    alternatives.push({
      assignee_id: candidates[i].user.id,
      assignee_name: candidates[i].user.name,
      load: candidates[i].load
    });
  }
  return {
    department: rule.department,
    assignee_id: best.user.id,
    assignee_name: best.user.name,
    deadline_hours: rule.hours,
    rule: ruleText(category, severity),
    rationale: rulePart + '；当前在办 ' + best.load.toString() + ' 件，负载最低',
    alternatives: alternatives
  };
}
