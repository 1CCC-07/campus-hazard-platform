"""智能派单与频发预警。

- 派单：结合「擅长评分 + 任务负载 + 公平性」。所有人初始不擅长（评分为 0），
  此时按负载最小均分；随处置数据积累，按擅长评分优先；当擅长者明显过载时顺延到次优者。
- 评分：每次验收通过后，用「结果质量（整改上传）+ 时效」综合打分，滚动更新擅长评分。
- 频发：某楼栋+类别在窗口内达到阈值，向主管预警并提供 AI 辅助的通告草稿。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .. import config
from ..database import now, parse_iso
from . import llm_provider
from .admin_service import get_thresholds

_OPEN = ("dispatched", "processing", "reviewing")


def _skills(user: Dict[str, Any]) -> Dict[str, Dict[str, float]]:
    try:
        raw = json.loads(user.get("skills_json") or "{}")
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def skill_score(user: Dict[str, Any], category: str) -> float:
    entry = _skills(user).get(category)
    if not entry:
        return 0.0
    n = float(entry.get("n", 0) or 0)
    s = float(entry.get("sum", 0) or 0)
    return (s / n) if n > 0 else 0.0


def _load_of(conn, agent_id: int) -> int:
    marks = ",".join("?" for _ in _OPEN)
    return conn.execute(
        f"SELECT COUNT(*) AS c FROM hazards WHERE assignee_id = ? AND status IN ({marks})",
        (agent_id, *_OPEN),
    ).fetchone()["c"]


def pick_best_assignee(conn, department: str, category: str) -> Optional[Dict[str, Any]]:
    """在部门内选择处置人：擅长优先 + 忙时顺延 + 任务量公平。"""
    agents = [dict(a) for a in conn.execute(
        "SELECT * FROM users WHERE role = 'agent' AND dept = ? AND status = 'active' ORDER BY id ASC",
        (department,),
    ).fetchall()]
    if not agents:
        return None
    loads = {a["id"]: _load_of(conn, a["id"]) for a in agents}
    avg = sum(loads.values()) / len(agents)
    # 公平性：仅把负载不超过「均值向上取整」的人纳入候选，避免把活堆给最闲的人；
    # 若全员都高负载（无候选），则放开为全体，仍选评分最高者。
    cap = int(avg) + (1 if avg > int(avg) else 0)
    candidates = [a for a in agents if loads[a["id"]] <= cap] or agents

    def key(a: Dict[str, Any]):
        return (-round(skill_score(a, category), 2), loads[a["id"]], a["id"])

    candidates.sort(key=key)
    best = candidates[0]
    best["_skill"] = round(skill_score(best, category), 2)
    best["_load"] = loads[best["id"]]
    return best


def record_skill(conn, agent_id: int, category: str, on_time: bool,
                 reject_count: int, photo_count: int) -> float:
    """验收通过后写入擅长评分（0–100 的样本，滚动平均）。返回该类别最新评分。"""
    row = conn.execute("SELECT skills_json FROM users WHERE id = ?", (agent_id,)).fetchone()
    if row is None:
        return 0.0
    skills = _skills(dict(row))
    sample = 60.0
    if photo_count >= 1:
        sample += 10.0
    if photo_count >= 2:
        sample += 5.0
    if on_time:
        sample += 15.0
    sample -= 5.0 * max(0, reject_count)
    sample = max(0.0, min(100.0, sample))
    entry = skills.get(category) or {"sum": 0.0, "n": 0}
    entry["sum"] = float(entry.get("sum", 0)) + sample
    entry["n"] = int(entry.get("n", 0)) + 1
    skills[category] = entry
    conn.execute("UPDATE users SET skills_json = ? WHERE id = ?",
                 (json.dumps(skills, ensure_ascii=False), agent_id))
    return round(entry["sum"] / entry["n"], 1)


# ---------------------------------------------------------------------------
# 频发预警 + AI 通告草稿
# ---------------------------------------------------------------------------
_NOTICE_HINT = {
    "fire": "严禁在楼梯口、走廊堆放杂物，保持消防通道畅通；发现火情隐患请立即上报。",
    "electric": "请勿私拉乱接电线，发现裸露、发热、冒烟等用电隐患请远离并立即上报。",
    "facility": "请注意脚下及设施安全，发现松动、破损请勿靠近并第一时间上报。",
    "environment": "雨后地滑，请注意慢行；发现积水、湿滑请及时上报以便处置。",
    "lab": "严格遵守实验室安全规范，规范存放试剂，杜绝泄漏与倾倒风险。",
    "traffic": "校园道路请减速慢行，注意行人；发现路面障碍请及时上报。",
    "other": "请注意人身安全，发现隐患请第一时间上报。",
}


def _category_label(cat: str) -> str:
    from .. import rules
    return rules.CATEGORY_LABELS.get(cat, cat)


def evaluate_frequent(conn, building_id: int, building_name: str, category: str) -> Optional[Dict[str, Any]]:
    """窗口内同楼栋+同类别的上报达到阈值则返回预警信息（含 AI 通告草稿），否则 None。"""
    th = get_thresholds(conn)
    threshold = int(th.get("frequent_event_count", 3))
    window_days = int(th.get("frequent_event_window_days", 7))
    since = now().timestamp() - window_days * 86400
    rows = conn.execute(
        "SELECT created_at FROM hazards WHERE building_id = ? AND category = ?", (building_id, category)
    ).fetchall()
    count = 0
    for r in rows:
        try:
            if parse_iso(r["created_at"]).timestamp() >= since:
                count += 1
        except Exception:  # noqa: BLE001
            continue
    if count < threshold:
        return None
    label = _category_label(category)
    hint = _NOTICE_HINT.get(category, _NOTICE_HINT["other"])
    notice = (
        f"【校园安全提醒】近期「{building_name}」{window_days} 天内发生 {count} 起「{label}」类隐患，"
        f"请各位同学、老师提高警惕。{hint} 感谢配合！"
    )
    return {"category": category, "count": count, "window_days": window_days,
            "building_id": building_id, "building_name": building_name, "notice": notice}


def notify_supervisors(conn, hazard_id: int, alert: Dict[str, Any]) -> List[int]:
    """向主管（is_supervisor / is_super）推送频发预警通知，返回被通知的用户 id。"""
    from .impl import add_notification, add_timeline
    sups = conn.execute(
        "SELECT id FROM users WHERE (is_supervisor = 1 OR is_super = 1) AND status = 'active'"
    ).fetchall()
    ids = [r["id"] for r in sups]
    content = (f"频发预警：{alert['building_name']} {alert['window_days']}天内 "
               f"{alert['count']} 起「{_category_label(alert['category'])}」隐患，建议组织针对性培训。")
    for uid in ids:
        add_notification(conn, uid, hazard_id, "alert", content + "\nAI 通告草案：" + alert["notice"])
    add_timeline(conn, hazard_id, None, "预警引擎", "frequent_alert", content,
                 {"category": alert["category"], "count": alert["count"],
                  "notice": alert["notice"]})
    return ids


# ---------------------------------------------------------------------------
# 指引的模型增强（可选）：失败/未配置一律返回 None，由调用方回退规则
# ---------------------------------------------------------------------------
_GUIDANCE_SYSTEM = """你是校园安全隐患整改指导助手。根据类别、驳回/退回原因与操作类型，
给出如何完善本次提交的中文建议。输出严格 JSON：
{"suggestions":["建议1","建议2","建议3"]}
要求：建议具体可执行、每条不超过 40 字、3–5 条，不要重复原因原文。只输出 JSON。"""


def refine_guidance(category: str, reason: str, operation: str,
                    base: Dict[str, Any], conn=None) -> Optional[Dict[str, Any]]:
    """调用已配置的大模型精炼建议；未配置或任何异常返回 None（不阻断主流程）。"""
    try:
        import json as _json
        import re as _re
        import httpx

        provider = llm_provider.resolve_active_provider(conn)
        if provider is None:
            return None
        label = _category_label(category)
        op_text = "重新提交整改" if operation == "rectify" else "重新上报隐患"
        user_text = (f"类别：{label}\n操作：{op_text}\n原因：{reason or '无（首次提交）'}\n"
                     f"现有规则建议：{'；'.join(base.get('suggestions', []))}")
        resp = httpx.post(
            llm_provider.chat_completions_url(provider),
            headers=llm_provider.chat_headers(provider),
            json={
                "model": provider["model"],
                "temperature": 0.3,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": _GUIDANCE_SYSTEM},
                    {"role": "user", "content": user_text},
                ],
            },
            timeout=config.AI_TIMEOUT,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        content = _re.sub(r"^```(?:json)?|```$", "", content.strip(), flags=_re.MULTILINE).strip()
        data = _json.loads(content)
        raw = data.get("suggestions") if isinstance(data, dict) else None
        items: List[str] = []
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, (str, int, float)) and not isinstance(item, bool):
                    text = str(item).strip()
                    if text and text not in items:
                        items.append(text[:80])
                if len(items) >= 5:
                    break
        if not items:
            return None
        return {
            "suggestions": items,
            "checklist": list(base.get("checklist", [])),
            "source": "model",
            "reason": reason,
        }
    except Exception:  # noqa: BLE001 - 模型不可用一律回退规则
        return None
