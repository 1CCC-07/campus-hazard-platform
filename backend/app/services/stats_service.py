"""看板统计服务：KPI / 趋势 / 分布 / 楼栋 / 人员（由 main 迁移而来，逻辑等价）。"""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List

from .. import database


def dashboard_overview(conn) -> Dict[str, Any]:
    now_dt = database.now()
    now_s = database.iso(now_dt)

    rows = [dict(r) for r in conn.execute("SELECT * FROM hazards ORDER BY created_at DESC, id DESC").fetchall()]
    main_rows = [r for r in rows if r["status"] != "merged"]
    open_statuses = ("pending", "dispatched", "processing", "reviewing")

    def is_overdue(r: Dict[str, Any]) -> bool:
        return r["status"] in open_statuses and r["deadline_at"] < now_s

    by_status = {k: 0 for k in ("pending", "dispatched", "processing", "reviewing", "closed", "merged")}
    by_severity = {"high": 0, "medium": 0, "low": 0}
    by_category = {k: 0 for k in ("fire", "electric", "facility", "environment", "lab", "traffic", "other")}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    for r in main_rows:
        by_severity[r["severity"]] = by_severity.get(r["severity"], 0) + 1
        by_category[r["category"]] = by_category.get(r["category"], 0) + 1

    closed = [r for r in main_rows if r["status"] == "closed" and r["closed_at"]]
    close_hours: List[float] = []
    for r in closed:
        try:
            delta = database.parse_iso(r["closed_at"]) - database.parse_iso(r["created_at"])
            close_hours.append(delta.total_seconds() / 3600.0)
        except Exception:  # noqa: BLE001
            continue
    avg_close = round(sum(close_hours) / len(close_hours), 1) if close_hours else 0.0
    on_time = 0
    for r in closed:
        if r["closed_at"] and r["closed_at"] <= r["deadline_at"]:
            on_time += 1
    on_time_rate = round(on_time * 100.0 / len(closed), 1) if closed else 100.0

    days: List[str] = []
    created_by_day: Dict[str, int] = {}
    closed_by_day: Dict[str, int] = {}
    for i in range(6, -1, -1):
        d = (now_dt - timedelta(days=i)).strftime("%Y-%m-%d")
        days.append(d)
        created_by_day[d] = 0
        closed_by_day[d] = 0
    for r in main_rows:
        d = r["created_at"][:10]
        if d in created_by_day:
            created_by_day[d] += 1
        cd = (r["closed_at"] or "")[:10]
        if cd in closed_by_day:
            closed_by_day[cd] += 1
    trend = [{"date": d, "created": created_by_day[d], "closed": closed_by_day[d]} for d in days]

    dept_load: Dict[str, Dict[str, Any]] = {}
    for r in main_rows:
        dept = r["department"] or "未分配"
        item = dept_load.setdefault(dept, {"department": dept, "active": 0, "closed": 0, "total": 0})
        item["total"] += 1
        if r["status"] in open_statuses:
            item["active"] += 1
        if r["status"] == "closed":
            item["closed"] += 1

    buildings = [dict(b) for b in conn.execute("SELECT * FROM buildings ORDER BY id ASC").fetchall()]
    bstats: Dict[int, Dict[str, Any]] = {}
    for b in buildings:
        bstats[b["id"]] = {"id": b["id"], "name": b["name"], "map_x": b["map_x"], "map_y": b["map_y"],
                           "description": b["description"], "total": 0, "active": 0, "high": 0}
    for r in main_rows:
        s = bstats.get(r["building_id"])
        if s is not None:
            s["total"] += 1
            if r["status"] in open_statuses:
                s["active"] += 1
            if r["severity"] == "high":
                s["high"] += 1

    agents = []
    for a in conn.execute("SELECT * FROM users WHERE role = 'agent' ORDER BY id ASC").fetchall():
        a = dict(a)
        load = sum(1 for r in main_rows if r["assignee_id"] == a["id"] and r["status"] in open_statuses)
        done = sum(1 for r in main_rows if r["assignee_id"] == a["id"] and r["status"] == "closed")
        agents.append({"id": a["id"], "name": a["name"], "dept": a["dept"], "title": a["title"],
                       "load": load, "done": done})

    recent = []
    for r in main_rows[:10]:
        recent.append({"id": r["id"], "code": r["code"], "title": r["title"], "severity": r["severity"],
                       "status": r["status"], "category": r["category"], "building_name": r["building_name"],
                       "location_detail": r["location_detail"], "assignee_name": r["assignee_name"],
                       "deadline_at": r["deadline_at"], "created_at": r["created_at"],
                       "report_count": r["report_count"], "overdue": is_overdue(r)})

    return {
        "kpi": {
            "total": len(main_rows),
            "active": sum(1 for r in main_rows if r["status"] in open_statuses),
            "pending": by_status["pending"],
            "processing": by_status["processing"],
            "reviewing": by_status["reviewing"],
            "closed": by_status["closed"],
            "overdue": sum(1 for r in main_rows if is_overdue(r)),
            "high": by_severity["high"],
            "avg_close_hours": avg_close,
            "on_time_rate": on_time_rate,
            "report_count": sum(r["report_count"] for r in main_rows),
            "merged": by_status["merged"],
        },
        "by_status": by_status,
        "by_severity": by_severity,
        "by_category": by_category,
        "trend": trend,
        "dept_load": sorted(dept_load.values(), key=lambda x: (-x["active"], x["department"])),
        "buildings": list(bstats.values()),
        "agents": agents,
        "recent": recent,
        "generated_at": now_s,
    }


def safety_report(conn, days: int = 30) -> Dict[str, Any]:
    """周期性校园安全报表 + 总结 + AI 建议（规则生成，可被真实模型替换）。"""
    from .. import rules
    days = max(1, min(365, days))
    now_dt = database.now()
    since = (now_dt - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM hazards WHERE created_at >= ? ORDER BY created_at DESC", (since,)).fetchall()]
    main_rows = [r for r in rows if r["status"] != "merged"]
    open_statuses = ("pending", "dispatched", "processing", "reviewing")

    by_cat: Dict[str, int] = {}
    by_sev = {"high": 0, "medium": 0, "low": 0}
    by_building: Dict[str, int] = {}
    for r in main_rows:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
        by_sev[r["severity"]] = by_sev.get(r["severity"], 0) + 1
        by_building[r["building_name"]] = by_building.get(r["building_name"], 0) + 1

    closed = [r for r in main_rows if r["status"] == "closed" and r["closed_at"]]
    handle_hours = []
    on_time = 0
    for r in closed:
        try:
            handle_hours.append((database.parse_iso(r["closed_at"]) - database.parse_iso(r["created_at"])).total_seconds() / 3600)
            if r["closed_at"] <= r["deadline_at"]:
                on_time += 1
        except Exception:  # noqa: BLE001
            continue
    avg_handle = round(sum(handle_hours) / len(handle_hours), 1) if handle_hours else 0.0
    on_time_rate = round(on_time * 100.0 / len(closed), 1) if closed else 100.0
    overdue_now = sum(1 for r in main_rows if r["status"] in open_statuses and r["deadline_at"] < database.now_iso())

    top_cats = sorted(by_cat.items(), key=lambda x: -x[1])[:3]
    top_buildings = sorted(by_building.items(), key=lambda x: -x[1])[:3]

    suggestions: List[str] = []
    if top_cats:
        c, n = top_cats[0]
        suggestions.append(f"「{rules.CATEGORY_LABELS.get(c, c)}」类隐患最多（{n} 起），建议作为专项治理重点。")
    if overdue_now > 0:
        suggestions.append(f"当前有 {overdue_now} 起事件已超期未闭环，建议督办责任部门尽快处置。")
    if on_time_rate < 80 and closed:
        suggestions.append(f"按期办结率 {on_time_rate}% 偏低，建议优化派单与处置时效管理。")
    if top_buildings:
        b, n = top_buildings[0]
        suggestions.append(f"「{b}」事件最多（{n} 起），建议加强该区域巡查与安全宣传。")
    if not suggestions:
        suggestions.append("本期整体安全态势平稳，建议保持现有巡查与上报机制。")

    summary = (
        f"近 {days} 天共受理隐患 {len(main_rows)} 起，其中高危 {by_sev['high']} 起，"
        f"已办结 {len(closed)} 起，按期办结率 {on_time_rate}%，平均办结 {avg_handle} 小时。"
    )
    return {
        "days": days,
        "total": len(main_rows),
        "by_category": by_cat,
        "by_severity": by_sev,
        "by_building": by_building,
        "closed": len(closed),
        "avg_handle_hours": avg_handle,
        "on_time_rate": on_time_rate,
        "overdue_now": overdue_now,
        "top_categories": [{"category": c, "label": rules.CATEGORY_LABELS.get(c, c), "count": n} for c, n in top_cats],
        "top_buildings": [{"building": b, "count": n} for b, n in top_buildings],
        "summary": summary,
        "ai_generated": True,
        "suggestions": suggestions,
    }
