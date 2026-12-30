/**
 * 规则化「完善建议」与整改要点清单（离线镜像 backend/app/domain/guidance.py）。
 * 纯函数、无网络/UI 依赖；Mock 与离线场景直接使用，"用模型生成"失败也回退到这里。
 */
import { GuidanceResult } from './models';

function checklistOf(category: string, operation: string): string[] {
  if (operation === 'report') {
    return ['隐患描述已补充完整（位置/现象/时间）', '楼栋与位置补充准确无误', '现场照片清晰、能反映隐患全貌'];
  }
  if (category === 'fire') {
    return ['疏散通道已完全畅通、无杂物堆放', '警示标识到位且清晰', '应急照明与疏散指示完好'];
  }
  if (category === 'electric') {
    return ['带电部位已封闭、无裸露', '通电测试正常、无异常发热', '整改后照片清晰可辨'];
  }
  if (category === 'facility') {
    return ['构件已加固或更换', '现场复检无松动', '警戒区域已清理或保留到位'];
  }
  if (category === 'environment') {
    return ['积水已清除、地面干燥', '防滑警示已布置', '渗漏点已排查'];
  }
  if (category === 'lab') {
    return ['泄漏物已按规程清除', '环境指标恢复正常', '危废已合规封存转移'];
  }
  if (category === 'traffic') {
    return ['照明或道路设施恢复正常', '临时警示已撤除或保留到位', '通行安全无隐患'];
  }
  return ['现场情况已核实', '处置措施已落实到位', '已回复上报人处置结果'];
}

function adviceOf(category: string): string[] {
  if (category === 'fire') {
    return ['清理占用通道的杂物并保持 24 小时畅通', '补齐并校准疏散指示与应急照明'];
  }
  if (category === 'electric') {
    return ['断电隔离后再作业，严禁带电操作', '由持证电工排查线路并更换老化部件'];
  }
  if (category === 'facility') {
    return ['先行设置警戒，防止人员靠近或使用', '加固或更换松动构件后现场复检'];
  }
  if (category === 'environment') {
    return ['及时清理积水并设置防滑警示', '排查渗漏源头，避免雨后反复'];
  }
  if (category === 'lab') {
    return ['按危化品规程隔离、吸附与转移', '作业人员穿戴防护用品并保持通风'];
  }
  if (category === 'traffic') {
    return ['修复前设置临时照明或警示标识', '恢复通行后复查路面与设施安全'];
  }
  return ['先核实现场情况再确定处置方案', '明确责任人与完成时间并留存记录'];
}

function reportAdviceOf(category: string): string[] {
  if (category === 'fire') {
    return ['补充通道堵塞的具体位置、影响范围与时长'];
  }
  if (category === 'electric') {
    return ['补充设备名称、裸露/发热位置与是否有人员触电风险'];
  }
  if (category === 'facility') {
    return ['补充损坏构件的位置与当前是否仍可正常使用'];
  }
  if (category === 'environment') {
    return ['补充积水/湿滑面积、发生时段与是否已设置警示'];
  }
  if (category === 'lab') {
    return ['补充涉及试剂种类、泄漏量与是否已隔离通风'];
  }
  if (category === 'traffic') {
    return ['补充路段位置、障碍物情况与是否影响正常通行'];
  }
  return ['补充隐患的具体位置、现象与可能的后果'];
}

/** 生成完善建议 + 要点清单（operation: rectify / report） */
export function buildGuidance(category: string, rejectReason: string, operation: string): GuidanceResult {
  const reason: string = rejectReason.trim();
  const op: string = operation === 'report' ? 'report' : 'rectify';
  const suggestions: string[] = [];
  if (reason.length > 0) {
    if (op === 'report') {
      suggestions.push('针对退回原因「' + reason + '」补充或修正后重新提交');
    } else {
      suggestions.push('针对驳回原因「' + reason + '」逐项落实，并在整改说明中回应');
    }
  }
  if (op === 'report') {
    const reportAdvice: string[] = reportAdviceOf(category);
    for (let i = 0; i < reportAdvice.length; i++) {
      suggestions.push(reportAdvice[i]);
    }
    suggestions.push('核对楼栋选择与位置补充，确保处置人能快速到场');
    suggestions.push('附上 1–3 张清晰的现场照片，突出隐患部位');
  } else {
    const advice: string[] = adviceOf(category);
    for (let i = 0; i < advice.length; i++) {
      suggestions.push(advice[i]);
    }
    suggestions.push('上传 1–3 张清晰的整改后照片，可对比整改前后');
    suggestions.push('整改说明写清处置措施、责任人与完成时间');
    if (reason.length === 0) {
      suggestions.unshift('如是首次提交，可对照下方要点逐条核对后再提交');
    }
  }
  return { suggestions: suggestions, checklist: checklistOf(category, op), source: 'rule', reason: reason };
}
