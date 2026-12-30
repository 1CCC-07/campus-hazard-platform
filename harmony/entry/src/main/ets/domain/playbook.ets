/**
 * 处置方案模板、处置建议与上报后临时应对策略（纯规则）。
 * 每类别维护步骤与验收要点；高等级在首部插入「立即管控/疏散」，低等级合并末两步。
 * owner_role ∈ {上报人, 处置人, 管理员, 专业机构}
 */
import { ActionPlan, AdviceGroups, PlanStep, TempGuide } from './models';

function step(order: number, action: string, ownerRole: string, etaHours: number, deliverable: string): PlanStep {
  return { order: order, action: action, owner_role: ownerRole, eta_hours: etaHours, deliverable: deliverable };
}

function normalize(steps: PlanStep[]): PlanStep[] {
  const out: PlanStep[] = [];
  for (let i = 0; i < steps.length; i++) {
    const s: PlanStep = steps[i];
    out.push(step(i + 1, s.action, s.owner_role, s.eta_hours, s.deliverable));
  }
  return out;
}

function fireSteps(): PlanStep[] {
  return [
    step(1, '设置警戒并清理疏散通道杂物', '处置人', 1, '通道恢复畅通、现场清理照片'),
    step(2, '检查疏散指示与应急照明是否完好', '处置人', 1, '设施检查记录'),
    step(3, '张贴禁止堆放警示标识并现场提醒', '处置人', 1, '警示标识布置照片'),
    step(4, '当日复查通道并留档', '管理员', 2, '复查记录与照片')
  ];
}

function electricSteps(): PlanStep[] {
  return [
    step(1, '立即断电并设置警示围挡', '处置人', 1, '断电与围挡照片'),
    step(2, '安排持证电工排查线路或更换灯具', '处置人', 4, '检修记录'),
    step(3, '通电测试并确认设备运行正常', '处置人', 2, '通电测试结果'),
    step(4, '整理线缆并拍照留档', '管理员', 1, '整改后照片')
  ];
}

function labSteps(): PlanStep[] {
  return [
    step(1, '疏散无关人员并开窗通风', '处置人', 1, '疏散与通风记录'),
    step(2, '穿戴防护用品、用吸附材料覆盖泄漏物', '处置人', 2, '现场处置照片'),
    step(3, '按危化品规程转移废液并封存', '专业机构', 4, '危废转移记录'),
    step(4, '复查环境指标并上报实验室管理中心', '管理员', 2, '环境复查报告')
  ];
}

function environmentSteps(): PlanStep[] {
  return [
    step(1, '放置防滑警示牌并临时隔离湿滑区域', '处置人', 1, '警示牌布置照片'),
    step(2, '清理积水并排查渗漏点', '处置人', 2, '清理与排查记录'),
    step(3, '高峰前完成清理并复查', '处置人', 2, '复查照片'),
    step(4, '告知上报人处置结果', '管理员', 1, '回复记录')
  ];
}

function facilitySteps(): PlanStep[] {
  return [
    step(1, '设置警戒区域，禁止人员靠近或使用', '处置人', 1, '警戒布置照片'),
    step(2, '安排维修人员加固或更换构件', '处置人', 8, '维修记录'),
    step(3, '现场复检设施稳固性', '处置人', 2, '复检记录'),
    step(4, '清理现场并拍照留档', '管理员', 1, '整改后照片')
  ];
}

function trafficSteps(): PlanStep[] {
  return [
    step(1, '现场核查线路与灯具故障原因', '处置人', 2, '核查记录'),
    step(2, '更换灯具或修复线路，恢复照明', '处置人', 4, '修复记录'),
    step(3, '修复前设置临时照明或警示标识', '处置人', 1, '临时措施照片'),
    step(4, '恢复通行后复查并拍照留档', '管理员', 1, '复查照片')
  ];
}

function otherSteps(): PlanStep[] {
  return [
    step(1, '安排人员现场核实情况', '处置人', 2, '核实记录'),
    step(2, '根据核实结果确定责任部门', '管理员', 2, '责任分工记录'),
    step(3, '组织实施处置并跟踪进度', '处置人', 8, '处置记录'),
    step(4, '处置完成后拍照留档并回复上报人', '管理员', 1, '回复与照片')
  ];
}

function baseSteps(category: string): PlanStep[] {
  if (category === 'fire') {
    return fireSteps();
  }
  if (category === 'electric') {
    return electricSteps();
  }
  if (category === 'lab') {
    return labSteps();
  }
  if (category === 'environment') {
    return environmentSteps();
  }
  if (category === 'facility') {
    return facilitySteps();
  }
  if (category === 'traffic') {
    return trafficSteps();
  }
  return otherSteps();
}

function emergencyStep(category: string): PlanStep {
  if (category === 'fire') {
    return step(1, '立即组织人员疏散并切断相关电源', '处置人', 1, '疏散完成确认');
  }
  if (category === 'lab') {
    return step(1, '立即隔离现场并启动危化品应急流程', '处置人', 1, '隔离与应急记录');
  }
  if (category === 'electric') {
    return step(1, '立即断电隔离，严禁带电作业', '处置人', 1, '断电隔离照片');
  }
  return step(1, '立即设置警戒并管控现场', '处置人', 1, '警戒照片');
}

function acceptPointsOf(category: string): string[] {
  if (category === 'fire') {
    return ['疏散通道完全畅通无杂物', '警示标识到位且清晰', '应急照明与指示完好'];
  }
  if (category === 'electric') {
    return ['带电部位已封闭、无裸露', '通电测试正常无异常', '整改后照片清晰可辨'];
  }
  if (category === 'lab') {
    return ['泄漏物已按规程清除', '环境指标恢复正常', '危废已合规转移'];
  }
  if (category === 'environment') {
    return ['积水清除、地面干燥', '防滑警示到位', '渗漏点已排查'];
  }
  if (category === 'facility') {
    return ['构件已加固或更换', '复检无松动', '现场已清理'];
  }
  if (category === 'traffic') {
    return ['照明或道路设施恢复正常', '临时警示已撤除或保留到位', '通行安全无隐患'];
  }
  return ['现场情况已核实', '责任部门处置到位', '已回复上报人'];
}

export function buildPlan(category: string, severity: string): ActionPlan {
  let steps: PlanStep[] = baseSteps(category);
  if (severity === 'high') {
    const withEmergency: PlanStep[] = [emergencyStep(category)];
    for (let i = 0; i < steps.length; i++) {
      withEmergency.push(steps[i]);
    }
    steps = withEmergency;
  } else if (severity === 'low' && steps.length > 3) {
    steps = steps.slice(0, steps.length - 1);
  }
  return { steps: normalize(steps), accept_points: acceptPointsOf(category) };
}

export function buildAdvice(category: string, severity: string): AdviceGroups {
  let immediate: string[] = [];
  let protection: string[] = [];
  let interim: string[] = [];
  let longterm: string[] = [];
  if (category === 'fire') {
    immediate = ['立即清理占用通道的杂物', '设置警戒并引导人员绕行', '检查应急照明与疏散指示'];
    protection = ['处置时佩戴口罩与手套', '避免吸入烟尘或接触尖锐杂物', '遇明火立即报警并撤离'];
    interim = ['通道保持 24 小时畅通', '临时安排人员巡查', '张贴禁止堆放标识'];
    longterm = ['建立楼道定期清理机制', '开展消防通道专项检查', '加强师生消防安全教育'];
  } else if (category === 'electric') {
    immediate = ['立即断电并设置警示围挡', '禁止非专业人员触碰带电部位', '排查周边线路'];
    protection = ['处置人员须持证并穿戴绝缘护具', '严禁带电作业', '使用验电工具确认断电'];
    interim = ['临时围挡隔离故障点', '安排应急照明', '通知相邻区域注意用电安全'];
    longterm = ['定期检查线路与配电设施', '更换老化线缆', '规范用电报修流程'];
  } else if (category === 'lab') {
    immediate = ['疏散无关人员并开窗通风', '隔离泄漏区域', '禁止混合或倾倒化学品'];
    protection = ['穿戴防护服、护目镜与手套', '避免直接接触泄漏物', '必要时佩戴呼吸防护'];
    interim = ['暂停相关实验', '设置警示并限制进入', '准备吸附与应急物资'];
    longterm = ['完善危化品台账与存放规范', '开展实验室安全培训', '定期演练应急处置'];
  } else if (category === 'environment') {
    immediate = ['放置防滑警示牌', '清理积水或垃圾', '封闭湿滑区域'];
    protection = ['清理时穿防滑鞋', '避免使用湿手接触电器', '注意来往人员安全'];
    interim = ['高峰时段加派保洁', '临时铺设防滑垫', '排查渗漏与排水'];
    longterm = ['完善排水与保洁制度', '定期检查易积水点', '加强环境卫生宣传'];
  } else if (category === 'facility') {
    immediate = ['设置警戒并禁止使用损坏设施', '临时加固或隔离', '排查相邻构件'];
    protection = ['维修时佩戴安全帽与手套', '高处作业系好安全带', '避免人员靠近作业区'];
    interim = ['临时封闭损坏区域', '安排替代设施', '张贴安全提示'];
    longterm = ['建立设施巡检台账', '定期维护加固', '及时更换老化构件'];
  } else if (category === 'traffic') {
    immediate = ['设置警示锥桶并临时管控', '核查照明或路面故障', '引导车辆行人绕行'];
    protection = ['作业人员穿戴反光背心', '夜间设置警示灯', '注意来往车辆'];
    interim = ['临时照明或警示标识', '高峰时段疏导交通', '限制危险路段通行'];
    longterm = ['定期检查道路设施', '完善照明与标识', '加强校园交通管理'];
  } else {
    immediate = ['安排人员现场核实', '设置必要警戒', '记录现场情况'];
    protection = ['核实人员注意自身安全', '避免盲目处置', '必要时联系专业机构'];
    interim = ['根据核实结果确定处置方案', '临时管控风险点', '及时反馈进展'];
    longterm = ['完善隐患排查机制', '明确责任分工', '加强日常巡查'];
  }

  if (severity === 'high') {
    const boosted: string[] = ['优先处置，必要时启动应急预案'];
    for (let i = 0; i < immediate.length; i++) {
      boosted.push(immediate[i]);
    }
    immediate = boosted;
  }
  return { immediate: immediate, protection: protection, interim: interim, longterm: longterm };
}

export const TEMP_GUIDE_NOTE: string = '处置人尚未到场，请优先保证自身安全，切勿盲目处置';

export function buildTempGuide(category: string): TempGuide {
  let items: string[] = [];
  if (category === 'fire') {
    items = ['远离火源与浓烟，切勿使用电梯', '保持疏散通道畅通，引导人员绕行', '发现明火立即拨打报警电话并撤离'];
  } else if (category === 'electric') {
    items = ['切勿触碰裸露电线或带电设备', '在确保安全的前提下断开电源', '设置警示并提醒他人远离'];
  } else if (category === 'lab') {
    items = ['立即开窗通风并撤离无关人员', '切勿混合或自行倾倒化学品', '避免直接接触泄漏物，等待专业人员'];
  } else if (category === 'environment') {
    items = ['绕行积水或湿滑区域', '提醒身边同学注意脚下', '可在安全位置放置临时警示物'];
  } else if (category === 'facility') {
    items = ['远离松动或损坏的设施', '不要使用存在隐患的构件', '提醒他人绕行并等待维修'];
  } else if (category === 'traffic') {
    items = ['夜间经过时使用手机照明并放慢速度', '绕行照明不足或破损路段', '注意来往车辆，勿在路中停留'];
  } else {
    items = ['保持安全距离，不要盲目靠近', '记录现场情况并提醒他人注意', '等待处置人员到场核实'];
  }
  return { title: '在你等待处置期间', items: items, note: TEMP_GUIDE_NOTE };
}
