"""建议分配：部门/时限由派单规则决定，处置人取部门内在办负载最小者（并列取 id 小）。"""
from __future__ import annotations

from typing import Any, Dict, List

from .rules import match_rule


def _candidates(conn, department: str) -> List[Dict[str, Any]]:
    agents = conn.execute(
        "SELECT * FROM users WHERE role = 'agent' AND dept = ? ORDER BY id ASC", (department,)
    ).fetchall()
    out: List[Dict[str, Any]] = []
    for a in agents:
        load = conn.execute(
            "SELECT COUNT(*) AS c FROM hazards WHERE assignee_id = ? AND status IN "
            "('dispatched','processing','reviewing')", (a["id"],)
        ).fetchone()["c"]
        out.append({"id": a["id"], "name": a["name"], "load": int(load)})
    out.sort(key=lambda x: (x["load"], x["id"]))
    return out


def build_recommendation(conn, category: str, severity: str) -> Dict[str, Any]:
    dept, hours, rule_text = match_rule(category, severity)
    candidates = _candidates(conn, dept)
    if not candidates:
        depts = [r["dept"] for r in conn.execute(
            "SELECT DISTINCT dept FROM users WHERE role = 'agent' AND dept != ? ORDER BY dept", (dept,)
        ).fetchall()]
        hint = "、".join(depts) if depts else "其他部门"
        return {
            "department": dept, "assignee_id": None, "assignee_name": None, "deadline_hours": hours,
            "rule": rule_text,
            "rationale": f"规则命中 {rule_text}；该部门暂无可用处置人，建议人工派单（候选部门：{hint}）",
            "alternatives": [],
        }
    best = candidates[0]
    alternatives = [{"assignee_id": c["id"], "assignee_name": c["name"], "load": c["load"]}
                    for c in candidates[1:]]
    return {
        "department": dept, "assignee_id": best["id"], "assignee_name": best["name"],
        "deadline_hours": hours, "rule": rule_text,
        "rationale": f"规则命中 {rule_text}；当前在办 {best['load']} 件，负载最低",
        "alternatives": alternatives,
    }
