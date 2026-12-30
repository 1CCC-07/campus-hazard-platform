"""业务字典与自动派单规则。

规则表是「确定性」的：AI 只负责研判类别与等级，派单部门与时限永远由此表给出，
保证同样的 category/severity 永远落到同样的责任部门和时限。
"""
from __future__ import annotations

from typing import Dict, Tuple

ROLE_LABELS = {"reporter": "上报人", "agent": "处置人", "admin": "管理员"}

CATEGORY_LABELS = {
    "fire": "消防",
    "electric": "用电",
    "facility": "设施",
    "environment": "环境卫生",
    "lab": "实验室",
    "traffic": "道路通行",
    "other": "其他",
}

SEVERITY_LABELS = {"high": "高危", "medium": "中危", "low": "低危"}

PRIORITY_LABELS = {"urgent": "紧急", "high": "高", "normal": "普通", "low": "低"}

# 严重度 → 初始优先级（create_hazard 自动设置；旧库回填同口径）
SEVERITY_TO_PRIORITY = {"high": "urgent", "medium": "high", "low": "normal"}


def initial_priority(severity: str) -> str:
    """按严重度给出初始优先级：high→urgent，medium→high，low→normal。"""
    return SEVERITY_TO_PRIORITY.get(severity, "normal")


STATUS_LABELS = {
    "pending": "待派单",
    "dispatched": "已派单",
    "processing": "处理中",
    "reviewing": "待验收",
    "closed": "已归档",
    "merged": "已合并",
    "returned": "已退回",
    "withdrawn": "已撤回",
}

ACTION_LABELS = {
    "created": "上报",
    "ai_classified": "AI 研判",
    "merged": "合并上报",
    "dispatched": "派单",
    "accepted": "接单",
    "submitted": "提交整改",
    "rejected": "验收驳回",
    "closed": "验收归档",
    "comment": "补充说明",
    "returned": "退回补充",
    "withdrawn": "撤回上报",
    "resubmitted": "重新上报",
    "priority": "调整优先级",
    "supervise": "督办提醒",
}

# 状态机：当前状态 -> 允许流转到的状态
STATUS_FLOW: Dict[str, Tuple[str, ...]] = {
    "pending": ("dispatched", "merged", "returned", "withdrawn"),
    "dispatched": ("processing", "merged", "returned", "withdrawn"),
    "processing": ("reviewing", "merged"),
    "reviewing": ("closed", "processing"),
    "closed": (),
    "merged": (),
    "returned": ("pending", "dispatched", "withdrawn"),
    "withdrawn": (),
}

# (category, severity) -> (责任部门, 时限小时)
DISPATCH_RULES: Dict[Tuple[str, str], Tuple[str, int]] = {
    ("fire", "high"): ("保卫处", 2),
    ("fire", "medium"): ("保卫处", 4),
    ("fire", "low"): ("保卫处", 8),
    ("electric", "high"): ("后勤保障部", 4),
    ("electric", "medium"): ("后勤保障部", 8),
    ("electric", "low"): ("后勤保障部", 24),
    ("facility", "high"): ("物业服务中心", 8),
    ("facility", "medium"): ("物业服务中心", 24),
    ("facility", "low"): ("物业服务中心", 48),
    ("environment", "high"): ("物业服务中心", 4),
    ("environment", "medium"): ("物业服务中心", 12),
    ("environment", "low"): ("物业服务中心", 24),
    ("lab", "high"): ("实验室管理中心", 2),
    ("lab", "medium"): ("实验室管理中心", 8),
    ("lab", "low"): ("实验室管理中心", 24),
    ("traffic", "high"): ("保卫处", 2),
    ("traffic", "medium"): ("保卫处", 6),
    ("traffic", "low"): ("保卫处", 24),
    ("other", "high"): ("学校办公室", 4),
    ("other", "medium"): ("学校办公室", 12),
    ("other", "low"): ("学校办公室", 24),
}


def match_rule(category: str, severity: str) -> Tuple[str, int, str]:
    """返回 (责任部门, 时限小时, 规则描述)。规则描述形如 'fire/high → 保卫处 / 2h'。"""
    dept, hours = DISPATCH_RULES.get((category, severity), ("学校办公室", 24))
    rule_text = f"{category}/{severity} → {dept} / {hours}h"
    return dept, hours, rule_text
