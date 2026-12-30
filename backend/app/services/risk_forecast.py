"""潜在危险预警（规则预测，零费用）：从既有事件数据中挖掘超期、迫近时限、
高危未闭环、待派单积压、同类复发与上升趋势，输出可解释的预警列表。"""
from __future__ import annotations

from typing import Any, Dict, List

from .. import rules
from ..database import now, parse_iso
from .admin_service import get_thresholds

LEVEL_RANK = {"high": 0, "medium": 1, "low": 2}
OPEN_STATUSES = ("pending", "dispatched", "processing", "reviewing")


def _cat_label(cat: str) -> str:
    return rules.CATEGORY_LABELS.get(cat, cat)


def _short(h: Dict[str, Any]) -> str:
    return f"{h.get('code', '')} {h.get('title', '')}".strip()


def compute_alerts(conn) -> Dict[str, Any]:
    th = get_thresholds(conn)
    freq_count = int(th.get("frequent_event_count", 3))
    window_days = int(th.get("frequent_event_window_days", 7))
    window_sec = window_days * 86400
    now_ts = now().timestamp()

    rows = conn.execute("SELECT * FROM hazards").fetchall()
    hazards: List[Dict[str, Any]] = [dict(r) for r in rows]

    overdue: List[Dict[str, Any]] = []
    imminent: List[Dict[str, Any]] = []
    high_open: List[Dict[str, Any]] = []
    pending: List[Dict[str, Any]] = []
    freq_map: Dict[str, int] = {}
    freq_sample: Dict[str, Dict[str, Any]] = {}
    cur_cat: Dict[str, int] = {}
    prev_cat: Dict[str, int] = {}

    for h in hazards:
        status = h.get("status", "")
        if status == "merged":
            continue
        is_open = status in OPEN_STATUSES
        # 时限
        deadline = h.get("deadline_at") or ""
        if is_open and deadline:
            try:
                rem_h = (parse_iso(deadline).timestamp() - now_ts) / 3600.0
                if rem_h < 0:
                    overdue.append(h)
                elif rem_h <= 4:
                    imminent.append(h)
            except Exception:  # noqa: BLE001
                pass
        if is_open and h.get("severity") == "high":
            high_open.append(h)
        if status == "pending":
            pending.append(h)
        # 频发/趋势（按创建时间窗口）
        try:
            ts = parse_iso(h.get("created_at", "")).timestamp()
        except Exception:  # noqa: BLE001
            continue
        cat = h.get("category", "")
        bld = h.get("building_name", "")
        if now_ts - ts <= window_sec:
            key = f"{bld}|{cat}"
            freq_map[key] = freq_map.get(key, 0) + 1
            freq_sample.setdefault(key, h)
            cur_cat[cat] = cur_cat.get(cat, 0) + 1
        elif now_ts - 2 * window_sec <= ts < now_ts - window_sec:
            prev_cat[cat] = prev_cat.get(cat, 0) + 1

    alerts: List[Dict[str, Any]] = []

    def add(level: str, kind: str, title: str, detail: str, suggestion: str, count: int,
            hazard_ids: List[int]) -> None:
        alerts.append({
            "level": level, "kind": kind, "title": title, "detail": detail,
            "suggestion": suggestion, "count": count, "hazard_ids": hazard_ids,
        })

    if overdue:
        sample = "；".join(_short(h) for h in overdue[:3])
        add("high" if len(overdue) >= 3 else "medium", "overdue",
            f"超期未处置 {len(overdue)} 起",
            f"已超过处置时限仍未闭环：{sample}" + ("等" if len(overdue) > 3 else ""),
            "请优先督办超期事件，明确责任人与完成时间。", len(overdue),
            [int(h["id"]) for h in overdue[:10]])
    if imminent:
        sample = "；".join(_short(h) for h in imminent[:3])
        add("medium", "imminent", f"迫近处置时限 {len(imminent)} 起",
            f"剩余时间不足 4 小时：{sample}" + ("等" if len(imminent) > 3 else ""),
            "提醒处置人尽快推进，避免转为超期。", len(imminent),
            [int(h["id"]) for h in imminent[:10]])
    if high_open:
        sample = "；".join(_short(h) for h in high_open[:3])
        add("high", "high_open", f"高危事件未闭环 {len(high_open)} 起",
            f"高危事件尚未完成闭环：{sample}" + ("等" if len(high_open) > 3 else ""),
            "高危事件建议提级盯办，确保按期闭环。", len(high_open),
            [int(h["id"]) for h in high_open[:10]])
    if len(pending) >= freq_count:
        sample = "；".join(_short(h) for h in pending[:3])
        add("medium", "pending_backlog", f"待派单积压 {len(pending)} 起",
            f"待派单事件较多：{sample}" + ("等" if len(pending) > 3 else ""),
            "建议及时派单，避免堆积影响处置时效。", len(pending),
            [int(h["id"]) for h in pending[:10]])

    for key, cnt in freq_map.items():
        if cnt < freq_count:
            continue
        bld, cat = key.split("|", 1)
        sample = freq_sample.get(key, {})
        hids = [int(sample["id"])] if sample.get("id") else []
        add("high" if cnt >= freq_count + 2 else "medium", "recurrence",
            f"「{bld}」{_cat_label(cat)}类疑似复发 {cnt} 起",
            f"近 {window_days} 天同一区域同类隐患重复出现 {cnt} 起，存在潜在风险聚集。",
            "建议对该区域开展专项排查，从源头治理。", cnt, hids)

    for cat, cur in cur_cat.items():
        prev = prev_cat.get(cat, 0)
        if cur >= 2 and cur > prev and (cur - prev) >= 2:
            add("low", "trend_rising",
                f"{_cat_label(cat)}类事件呈上升趋势",
                f"近 {window_days} 天 {cur} 起，上一周期 {prev} 起。",
                "关注该类隐患的变化，提前部署防范措施。", cur, [])

    alerts.sort(key=lambda a: (LEVEL_RANK.get(a["level"], 9), -int(a["count"])))
    return {"generated_at": now().isoformat(), "total": len(alerts), "alerts": alerts}


def push_alerts(conn, actor_id: Any = None) -> Dict[str, Any]:
    """把高风险/中风险预警推送到主管与超管的消息中心，返回推送结果。"""
    from .impl import add_notification
    from .admin_service import record_audit
    from ..core import audit_context

    data = compute_alerts(conn)
    pushable = [a for a in data["alerts"] if a["level"] in ("high", "medium")]
    if not pushable:
        audit_context.mark_skip()  # 无预警可推，未产生写入
        return {"notified": 0, "recipients": 0, "alerts": 0}
    sups = conn.execute(
        "SELECT id FROM users WHERE (is_supervisor = 1 OR is_super = 1) AND status = 'active'"
    ).fetchall()
    recipients = [r["id"] for r in sups]
    for a in pushable:
        hids = a.get("hazard_ids") or []
        hid = int(hids[0]) if hids else 0
        content = f"[{a['level'] == 'high' and '高风险' or '中风险'}] {a['title']}：{a['suggestion']}"
        for uid in recipients:
            add_notification(conn, uid, hid, "alert", content)
    record_audit(conn, actor_id, "risk_alert.push", "risk_alert", None,
                 {"alerts": len(pushable), "recipients": len(recipients)})
    return {"notified": len(pushable) * len(recipients), "recipients": len(recipients),
            "alerts": len(pushable)}
