/**
 * 风险评分（确定性公式）：
 * score = min(100, round(base[category] * weight[severity] + placeBonus + countBonus))
 * 阈值：>=80 critical / 60-79 major / 40-59 general / <40 low
 */
import { RiskAssessment } from './models';

const BASE: Map<string, number> = new Map<string, number>([
  ['fire', 46],
  ['electric', 38],
  ['lab', 50],
  ['facility', 32],
  ['environment', 30],
  ['traffic', 34],
  ['other', 26]
]);

const WEIGHT: Map<string, number> = new Map<string, number>([
  ['high', 1.25],
  ['medium', 1.0],
  ['low', 0.78]
]);

const CATEGORY_NAME: Map<string, string> = new Map<string, string>([
  ['fire', '消防'],
  ['electric', '用电'],
  ['lab', '实验室'],
  ['facility', '设施'],
  ['environment', '环境卫生'],
  ['traffic', '道路通行'],
  ['other', '其他']
]);

function baseOf(category: string): number {
  const v: number | undefined = BASE.get(category);
  return v !== undefined ? v : 26;
}

function weightOf(severity: string): number {
  const v: number | undefined = WEIGHT.get(severity);
  return v !== undefined ? v : 1.0;
}

function categoryName(category: string): string {
  const v: string | undefined = CATEGORY_NAME.get(category);
  return v !== undefined ? v : '其他';
}

class PlaceScore {
  bonus: number;
  label: string;

  constructor(bonus: number, label: string) {
    this.bonus = bonus;
    this.label = label;
  }
}

function placeScore(buildingName: string): PlaceScore {
  if (buildingName.indexOf('食堂') >= 0) {
    return new PlaceScore(10, '食堂属人员密集场所');
  }
  if (buildingName.indexOf('公寓') >= 0 || buildingName.indexOf('宿舍') >= 0) {
    return new PlaceScore(10, '学生公寓人员密集、夜间疏散风险高');
  }
  if (buildingName.indexOf('教学楼') >= 0) {
    return new PlaceScore(8, '教学楼师生活动密集');
  }
  if (buildingName.indexOf('图书馆') >= 0) {
    return new PlaceScore(8, '图书馆人员密集且藏书可燃');
  }
  if (buildingName.indexOf('体育馆') >= 0) {
    return new PlaceScore(8, '体育馆大型活动时人员高度集中');
  }
  if (buildingName.indexOf('实验楼') >= 0 || buildingName.indexOf('实验') >= 0) {
    return new PlaceScore(6, '实验楼存在危化品与专业设备');
  }
  return new PlaceScore(2, '普通区域，人员流动相对有限');
}

function levelOf(score: number): string {
  if (score >= 80) {
    return 'critical';
  }
  if (score >= 60) {
    return 'major';
  }
  if (score >= 40) {
    return 'general';
  }
  return 'low';
}

function levelLabelOf(level: string): string {
  if (level === 'critical') {
    return '重大';
  }
  if (level === 'major') {
    return '较大';
  }
  if (level === 'general') {
    return '一般';
  }
  return '低';
}

function impactOf(category: string): string {
  if (category === 'fire') {
    return '可能阻断疏散通道，一旦起火将迅速蔓延并威胁整栋楼人员安全。';
  }
  if (category === 'electric') {
    return '存在触电与电气火灾风险，可能波及相邻区域供电与人员安全。';
  }
  if (category === 'lab') {
    return '危化品泄漏或设备故障可能造成灼伤、中毒，并影响相邻实验室。';
  }
  if (category === 'facility') {
    return '设施损坏可能造成磕碰、坠落伤害，影响师生活动区域通行。';
  }
  if (category === 'environment') {
    return '环境卫生问题易致人员滑倒、滋生蚊虫，影响师生健康。';
  }
  if (category === 'traffic') {
    return '道路通行隐患易引发交通事故，或阻碍应急车辆通行。';
  }
  return '现场情况尚需核实，可能影响师生正常学习生活。';
}

export function assessRisk(category: string, severity: string, buildingName: string,
  reportCount: number): RiskAssessment {
  const base: number = baseOf(category);
  const weight: number = weightOf(severity);
  const place: PlaceScore = placeScore(buildingName);
  const count: number = reportCount > 1 ? Math.min(10, (reportCount - 1) * 4) : 0;
  const raw: number = base * weight + place.bonus + count;
  const score: number = Math.min(100, Math.round(raw));
  const level: string = levelOf(score);

  const factors: string[] = [];
  factors.push(categoryName(category) + '类基准分 ' + base.toString());
  factors.push(severity === 'high' ? '等级为高危，权重 ×1.25' :
    (severity === 'medium' ? '等级为中危，权重 ×1.0' : '等级为低危，权重 ×0.78'));
  factors.push(place.label + '，场所加成 +' + place.bonus.toString());
  if (count > 0) {
    factors.push('已有 ' + reportCount.toString() + ' 人上报，人数加成 +' + count.toString());
  }

  const basis: string[] = [];
  basis.push('依据类别基准分与等级权重计算基础风险。');
  basis.push('结合场所人员密集程度进行加成：' + place.label + '。');
  if (count > 0) {
    basis.push('同一隐患已有多人上报，说明问题持续存在或影响面较广。');
  } else {
    basis.push('暂无多人重复上报，影响面以单次上报信息为准。');
  }
  if (severity === 'high') {
    basis.push('研判等级为高危，须优先处置并关注现场变化。');
  }

  return {
    score: score,
    level: level,
    level_label: levelLabelOf(level),
    factors: factors,
    impact: impactOf(category),
    basis: basis
  };
}
