"""字典服务：输出类别/等级/状态/动作/通知类型，供 Web 与客户端核对（只增不改）。"""
from __future__ import annotations

from typing import Any, Dict, List

from .. import rules

NOTIFY_LABELS = {
    "task": "任务派发",
    "merge": "上报合并",
    "report": "上报成功",
    "progress": "处置进展",
    "closed": "验收归档",
    "rejected": "验收驳回",
    "review": "待验收",
    "comment": "补充说明",
    "supervise": "督办提醒",
}

ACCOUNTABILITY_STATUS_LABELS = {
    "pending": "待确认",
    "confirmed": "已确认",
    "waived": "已否决",
}


def _entries(labels: Dict[str, str]) -> List[Dict[str, Any]]:
    return [{"key": k, "label": v} for k, v in labels.items()]


def dictionaries() -> Dict[str, Any]:
    return {
        "categories": _entries(rules.CATEGORY_LABELS),
        "severities": _entries(rules.SEVERITY_LABELS),
        "statuses": _entries(rules.STATUS_LABELS),
        "priorities": _entries(rules.PRIORITY_LABELS),
        "actions": _entries(rules.ACTION_LABELS),
        "notify_types": _entries(NOTIFY_LABELS),
        "accountability_statuses": _entries(ACCOUNTABILITY_STATUS_LABELS),
    }
