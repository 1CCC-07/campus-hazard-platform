"""规则化「完善建议」与整改要点清单（离线、确定性、可复现）。

单一来源：后端 HTTP/Web 直接使用；客户端 `domain/guidance.ets` 保持离线镜像，
两端输出保持一致（同一类别 → 同一要点清单）。不依赖任何外部服务。
"""
from __future__ import annotations

from typing import Any, Dict, List

# 类别 -> 逐条对照的「整改要点」（与 domain/playbook.py 的验收要点同源口径）
_CHECKLIST: Dict[str, List[str]] = {
    "fire": ["疏散通道已完全畅通、无杂物堆放", "警示标识到位且清晰", "应急照明与疏散指示完好"],
    "electric": ["带电部位已封闭、无裸露", "通电测试正常、无异常发热", "整改后照片清晰可辨"],
    "facility": ["构件已加固或更换", "现场复检无松动", "警戒区域已清理或保留到位"],
    "environment": ["积水已清除、地面干燥", "防滑警示已布置", "渗漏点已排查"],
    "lab": ["泄漏物已按规程清除", "环境指标恢复正常", "危废已合规封存转移"],
    "traffic": ["照明或道路设施恢复正常", "临时警示已撤除或保留到位", "通行安全无隐患"],
    "other": ["现场情况已核实", "处置措施已落实到位", "已回复上报人处置结果"],
}

# 类别 -> 整改建议（处置视角）
_ADVICE: Dict[str, List[str]] = {
    "fire": ["清理占用通道的杂物并保持 24 小时畅通", "补齐并校准疏散指示与应急照明"],
    "electric": ["断电隔离后再作业，严禁带电操作", "由持证电工排查线路并更换老化部件"],
    "facility": ["先行设置警戒，防止人员靠近或使用", "加固或更换松动构件后现场复检"],
    "environment": ["及时清理积水并设置防滑警示", "排查渗漏源头，避免雨后反复"],
    "lab": ["按危化品规程隔离、吸附与转移", "作业人员穿戴防护用品并保持通风"],
    "traffic": ["修复前设置临时照明或警示标识", "恢复通行后复查路面与设施安全"],
    "other": ["先核实现场情况再确定处置方案", "明确责任人与完成时间并留存记录"],
}

# 上报视角（退回补充）建议
_REPORT_ADVICE: Dict[str, List[str]] = {
    "fire": ["补充通道堵塞的具体位置、影响范围与时长"],
    "electric": ["补充设备名称、裸露/发热位置与是否有人员触电风险"],
    "facility": ["补充损坏构件的位置与当前是否仍可正常使用"],
    "environment": ["补充积水/湿滑面积、发生时段与是否已设置警示"],
    "lab": ["补充涉及试剂种类、泄漏量与是否已隔离通风"],
    "traffic": ["补充路段位置、障碍物情况与是否影响正常通行"],
    "other": ["补充隐患的具体位置、现象与可能的后果"],
}


def _checklist_for(category: str, operation: str) -> List[str]:
    if operation == "report":
        return ["隐患描述已补充完整（位置/现象/时间）", "楼栋与位置补充准确无误", "现场照片清晰、能反映隐患全貌"]
    return list(_CHECKLIST.get(category, _CHECKLIST["other"]))


def build_guidance(category: str, reject_reason: str = "", operation: str = "rectify") -> Dict[str, Any]:
    """返回 {suggestions, checklist, source, reason}。"""
    reason = (reject_reason or "").strip()
    op = operation if operation in ("rectify", "report") else "rectify"
    cat = category if category in _ADVICE else "other"
    suggestions: List[str] = []
    if reason:
        if op == "report":
            suggestions.append(f"针对退回原因「{reason}」补充或修正后重新提交")
        else:
            suggestions.append(f"针对驳回原因「{reason}」逐项落实，并在整改说明中回应")
    if op == "report":
        suggestions.extend(_REPORT_ADVICE.get(cat, _REPORT_ADVICE["other"]))
        suggestions.append("核对楼栋选择与位置补充，确保处置人能快速到场")
        suggestions.append("附上 1–3 张清晰的现场照片，突出隐患部位")
    else:
        suggestions.extend(_ADVICE.get(cat, _ADVICE["other"]))
        suggestions.append("上传 1–3 张清晰的整改后照片，可对比整改前后")
        suggestions.append("整改说明写清处置措施、责任人与完成时间")
    if not reason and op == "rectify":
        suggestions.insert(0, "如是首次提交，可对照下方要点逐条核对后再提交")
    return {
        "suggestions": suggestions,
        "checklist": _checklist_for(cat, op),
        "source": "rule",
        "reason": reason,
    }
