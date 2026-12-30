"""风险评分（确定性公式），与客户端 domain/risk.ets 保持一致。

score = min(100, round(base[category] * weight[severity] + place_bonus + count_bonus))
阈值：>=80 critical / 60-79 major / 40-59 general / <40 low
"""
from __future__ import annotations

from typing import Dict, List

BASE = {"fire": 46, "electric": 38, "lab": 50, "facility": 32, "environment": 30, "traffic": 34, "other": 26}
WEIGHT = {"high": 1.25, "medium": 1.0, "low": 0.78}
CATEGORY_NAMES = {"fire": "消防", "electric": "用电", "lab": "实验室", "facility": "设施",
                  "environment": "环境卫生", "traffic": "道路通行", "other": "其他"}


def _place(building_name: str) -> Dict[str, object]:
    name = building_name or ""
    if "食堂" in name:
        return {"bonus": 10, "label": "食堂属人员密集场所"}
    if "公寓" in name or "宿舍" in name:
        return {"bonus": 10, "label": "学生公寓人员密集、夜间疏散风险高"}
    if "教学楼" in name:
        return {"bonus": 8, "label": "教学楼师生活动密集"}
    if "图书馆" in name:
        return {"bonus": 8, "label": "图书馆人员密集且藏书可燃"}
    if "体育馆" in name:
        return {"bonus": 8, "label": "体育馆大型活动时人员高度集中"}
    if "实验" in name:
        return {"bonus": 6, "label": "实验楼存在危化品与专业设备"}
    return {"bonus": 2, "label": "普通区域，人员流动相对有限"}


def _level(score: int) -> str:
    if score >= 80:
        return "critical"
    if score >= 60:
        return "major"
    if score >= 40:
        return "general"
    return "low"


def _level_label(level: str) -> str:
    return {"critical": "重大", "major": "较大", "general": "一般", "low": "低"}[level]


def _impact(category: str) -> str:
    return {
        "fire": "可能阻断疏散通道，一旦起火将迅速蔓延并威胁整栋楼人员安全。",
        "electric": "存在触电与电气火灾风险，可能波及相邻区域供电与人员安全。",
        "lab": "危化品泄漏或设备故障可能造成灼伤、中毒，并影响相邻实验室。",
        "facility": "设施损坏可能造成磕碰、坠落伤害，影响师生活动区域通行。",
        "environment": "环境卫生问题易致人员滑倒、滋生蚊虫，影响师生健康。",
        "traffic": "道路通行隐患易引发交通事故，或阻碍应急车辆通行。",
        "other": "现场情况尚需核实，可能影响师生正常学习生活。",
    }[category]


def assess_risk(category: str, severity: str, building_name: str, report_count: int) -> Dict[str, object]:
    base = BASE.get(category, 26)
    weight = WEIGHT.get(severity, 1.0)
    place = _place(building_name)
    bonus = int(place["bonus"])
    count = min(10, (report_count - 1) * 4) if report_count > 1 else 0
    score = min(100, round(base * weight + bonus + count))
    level = _level(score)
    factors: List[str] = [
        f"{CATEGORY_NAMES.get(category, '其他')}类基准分 {base}",
        {"high": "等级为高危，权重 ×1.25", "medium": "等级为中危，权重 ×1.0",
         "low": "等级为低危，权重 ×0.78"}.get(severity, "等级权重 ×1.0"),
        f"{place['label']}，场所加成 +{bonus}",
    ]
    if count > 0:
        factors.append(f"已有 {report_count} 人上报，人数加成 +{count}")
    basis: List[str] = [
        "依据类别基准分与等级权重计算基础风险。",
        f"结合场所人员密集程度进行加成：{place['label']}。",
        "同一隐患已有多人上报，说明问题持续存在或影响面较广。" if count > 0
        else "暂无多人重复上报，影响面以单次上报信息为准。",
    ]
    if severity == "high":
        basis.append("研判等级为高危，须优先处置并关注现场变化。")
    return {"score": score, "level": level, "level_label": _level_label(level),
            "factors": factors, "impact": _impact(category), "basis": basis}
