/**
 * Mock AI 辅助：类别模板文案、风险/方案/建议/建议分配/临时应对的装配，
 * 以及规则研判、标题生成与 72h 文本相似度去重（对齐 backend/app/services.py）。
 */
import { AiResult, Hazard } from '../domain/models';
import { assessRisk } from '../domain/risk';
import { buildAdvice, buildPlan, buildTempGuide } from '../domain/playbook';
import { buildRecommendation } from '../domain/recommendation';
import { mockStore } from './MockSeed';

export function categoryLabelText(c: string): string {
  if (c === 'fire') {
    return '消防';
  }
  if (c === 'electric') {
    return '用电';
  }
  if (c === 'facility') {
    return '设施';
  }
  if (c === 'environment') {
    return '环境卫生';
  }
  if (c === 'lab') {
    return '实验室';
  }
  if (c === 'traffic') {
    return '道路通行';
  }
  return '其他';
}

export function severityLabelText(s: string): string {
  if (s === 'high') {
    return '高危';
  }
  if (s === 'medium') {
    return '中危';
  }
  return '低危';
}

function baseSummary(category: string, buildingName: string, location: string, desc: string): string {
  const loc: string = buildingName + (location ? location : '');
  if (category === 'fire') {
    return loc + '疏散通道被杂物占用，影响人员紧急疏散。';
  }
  if (category === 'electric') {
    return loc + '存在用电安全隐患，需尽快安排电工处置。';
  }
  if (category === 'lab') {
    return loc + '发生实验室试剂泄漏，需按危化品流程处置。';
  }
  if (category === 'environment') {
    return loc + '地面存在积水，湿滑易导致人员滑倒。';
  }
  if (category === 'traffic') {
    return loc + '道路照明设施故障，夜间通行存在安全隐患。';
  }
  if (category === 'facility') {
    return loc + '公共设施出现损坏松动，需尽快维修加固。';
  }
  return loc + '：' + desc;
}

function baseHazards(category: string): string[] {
  if (category === 'fire') {
    return ['杂物占用疏散通道', '纸箱等属可燃物，遇明火易迅速蔓延', '楼梯间宽度不足，影响紧急疏散与救援'];
  }
  if (category === 'electric') {
    return ['带电部位裸露，存在触电风险', '线路过载或接触不良，易引发电气火灾'];
  }
  if (category === 'lab') {
    return ['化学品泄漏，存在灼伤、中毒风险', '挥发性气体扩散可能影响周边实验室'];
  }
  if (category === 'environment') {
    return ['地面湿滑易致滑倒摔伤', '积水可能引发滑倒纠纷或电器受潮'];
  }
  if (category === 'traffic') {
    return ['夜间照明不足，通行视线差', '存在摔伤、碰撞风险'];
  }
  if (category === 'facility') {
    return ['设施构件松动，存在脱落、坠落风险', '学生课间经过易发生碰撞或摔伤'];
  }
  return ['现场情况需进一步核实', '存在影响师生安全的不确定因素'];
}

function baseActions(category: string): string[] {
  if (category === 'fire') {
    return ['立即清理现场杂物，恢复通道畅通', '设置禁止堆放警示标识', '当日复查并拍照留档'];
  }
  if (category === 'electric') {
    return ['立即断电并设置警示围挡', '安排持证电工检修或更换线缆、灯具', '检修完成后通电测试并拍照留档'];
  }
  if (category === 'lab') {
    return ['立即疏散周边人员并开窗通风', '穿戴防护用品用吸附材料覆盖处理', '联系实验室管理中心专业处置并上报'];
  }
  if (category === 'environment') {
    return ['立即放置防滑警示牌', '安排保洁清理积水并排查渗漏点', '用餐高峰前完成清理并复查'];
  }
  if (category === 'traffic') {
    return ['现场核查线路与灯具故障原因', '更换灯具或修复线路，恢复照明', '修复前设置临时照明或警示标识'];
  }
  if (category === 'facility') {
    return ['设置警戒区域，禁止人员靠近或使用', '安排维修人员加固或更换构件', '维修完成后现场复检并拍照留档'];
  }
  return ['安排人员现场核实情况', '根据核实结果确定责任部门并处置', '处置完成后拍照留档并回复上报人'];
}

function guidelineRef(category: string): string {
  if (category === 'fire') {
    return 'YJ-01';
  }
  if (category === 'electric') {
    return 'YJ-02';
  }
  if (category === 'lab') {
    return 'YJ-03';
  }
  if (category === 'environment') {
    return 'YJ-04';
  }
  if (category === 'traffic') {
    return 'YJ-05';
  }
  if (category === 'facility') {
    return 'YJ-06';
  }
  return 'YJ-07';
}

/** 装配完整 AI 结果（含决策增强字段） */
export function buildAiFull(category: string, severity: string, buildingName: string, location: string,
  desc: string, reportCount: number): AiResult {
  const ai: AiResult = {
    summary: baseSummary(category, buildingName, location, desc),
    hazards: baseHazards(category),
    actions: baseActions(category),
    guideline_refs: [guidelineRef(category)]
  };
  ai.risk = assessRisk(category, severity, buildingName, reportCount);
  ai.plan = buildPlan(category, severity);
  ai.advice = buildAdvice(category, severity);
  ai.recommendation = buildRecommendation(category, severity, mockStore.users, mockStore.hazards);
  ai.temp_guide = buildTempGuide(category);
  return ai;
}

export function analyzeMock(desc: string): string[] {
  if (desc.includes('纸箱') && (desc.includes('楼梯') || desc.includes('通道'))) {
    return ['fire', 'high'];
  }
  if (desc.includes('试剂') || desc.includes('化学品') || desc.includes('泄漏')) {
    return ['lab', 'high'];
  }
  if (desc.includes('配电箱') || desc.includes('电线') || desc.includes('裸露') || desc.includes('触电') ||
    desc.includes('充电') || desc.includes('指示灯') || desc.includes('插座')) {
    return ['electric', 'medium'];
  }
  if (desc.includes('积水') || desc.includes('湿滑') || desc.includes('垃圾') || desc.includes('异味')) {
    return ['environment', 'medium'];
  }
  if (desc.includes('路灯') || desc.includes('井盖') || desc.includes('路面')) {
    return ['traffic', 'medium'];
  }
  if (desc.includes('护栏') || desc.includes('扶手') || desc.includes('桌椅') || desc.includes('座椅') ||
    desc.includes('螺丝') || desc.includes('松动') || desc.includes('损坏')) {
    return ['facility', 'medium'];
  }
  return ['other', 'low'];
}

export function mockTitle(category: string, desc: string): string {
  if (category === 'fire' && desc.includes('纸箱')) {
    return '消防通道被杂物堵塞';
  }
  if (category === 'electric' && desc.includes('配电箱')) {
    return '配电箱门未关 / 电线裸露';
  }
  if (category === 'electric') {
    return '用电安全隐患';
  }
  if (category === 'lab') {
    return '实验室试剂泄漏';
  }
  if (category === 'environment') {
    return '地面积水湿滑';
  }
  if (category === 'traffic') {
    return '校园路灯不亮';
  }
  if (category === 'facility') {
    return '公共设施损坏松动';
  }
  return desc.length > 16 ? desc.substring(0, 16) : desc;
}

const PUNCT: RegExp = new RegExp('[\\s，。、；：！？,.;:!?~～\\-—_（）()【】\\[\\]“”"\'‘’]+', 'g');

function normalizeText(text: string): string {
  return text.replace(PUNCT, '').toLowerCase();
}

export function textSimilarity(a: string, b: string): number {
  const na: string = normalizeText(a);
  const nb: string = normalizeText(b);
  if (na.length < 2 || nb.length < 2) {
    return na === nb && na.length > 0 ? 1.0 : 0.0;
  }
  const ga: Set<string> = new Set<string>();
  const gb: Set<string> = new Set<string>();
  for (let i = 0; i < na.length - 1; i++) {
    ga.add(na.substring(i, i + 2));
  }
  for (let i = 0; i < nb.length - 1; i++) {
    gb.add(nb.substring(i, i + 2));
  }
  let inter: number = 0;
  ga.forEach((g: string) => {
    if (gb.has(g)) {
      inter = inter + 1;
    }
  });
  return 2.0 * inter / (ga.size + gb.size);
}

export function findDuplicate(buildingId: number, description: string, category: string,
  excludeId: number = 0): Hazard | null {
  const cutoff: number = Date.now() - 72 * 3600 * 1000;
  let best: Hazard | null = null;
  let bestScore: number = 0;
  for (let i = 0; i < mockStore.hazards.length; i++) {
    const h: Hazard = mockStore.hazards[i];
    if (h.status === 'closed' || h.status === 'merged' || h.merged_into_id !== null ||
      h.building_id !== buildingId || (excludeId > 0 && h.id === excludeId)) {
      continue;
    }
    const created: number = Date.parse(h.created_at);
    if (!Number.isNaN(created) && created < cutoff) {
      continue;
    }
    const sim: number = textSimilarity(description, h.description);
    const threshold: number = h.category === category ? 0.28 : 0.42;
    if (sim >= threshold && sim > bestScore) {
      best = h;
      bestScore = sim;
    }
  }
  return best;
}
