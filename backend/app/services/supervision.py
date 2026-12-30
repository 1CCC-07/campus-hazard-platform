"""督办提醒、问责记录与督办超时列表。

口径（与 services/permissions.py 一致）：
- 发起督办 / 申请问责：can_supervise（is_super / is_supervisor）；
- 查看问责记录、督办超时列表：can_view_accountability（is_super / is_supervisor）；
- 确认 / 否决问责记录：仅 can_confirm_accountability（is_super）；
- 超管申请问责时直接生成 confirmed 记录（confirmed_by=超管）；主管申请生成 pending 记录，等超管确认；
- 对主管（is_supervisor）督办才允许 request_accountability（服务端校验 target 是主管）；
- 督办超时列表：status='reviewing' 且 deadline_at 已过；给 active 主管发 `supervise` 提醒，
  同一 hazard + 主管 24 小时内去重（按超时提醒内容标记去重）。
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List, Optional

from .. import config, database
from ..core.errors import BizError
from ..database import iso, now, now_iso, parse_iso

_ACCOUNTABILITY_STATUSES = ("pending", "confirmed", "waived")
_OVERDUE_MARK = "已超过验收时限"


def _get_hazard_row(conn, hazard_id: int):
    row = conn.execute("SELECT * FROM hazards WHERE id = ?", (hazard_id,)).fetchone()
    if row is None:
        raise BizError("事件不存在或已被删除", 40402, 404)
    return row


def _get_user(conn, user_id: int) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise BizError("用户不存在", 40401, 404)
    return dict(row)


def _with_hazard(conn, d: Dict[str, Any]) -> Dict[str, Any]:
    hz = conn.execute("SELECT code, title FROM hazards WHERE id = ?", (d["hazard_id"],)).fetchone()
    if hz is not None:
        d["hazard_code"] = hz["code"]
        d["hazard_title"] = hz["title"]
    return d


def _record_dict(conn, record_id: int) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM accountability_records WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        raise BizError("问责记录不存在", 40405, 404)
    return _with_hazard(conn, dict(row))


def create_supervise(conn, hazard_id: int, operator_id: int, target_user_id: int, note: str,
                     request_accountability: bool = False,
                     accountability_reason: str = "") -> Dict[str, Any]:
    """发起督办提醒（可同时申请问责）：写时间轴 supervise / 审计 / 通知 target。"""
    from . import permissions
    from .impl import add_notification, add_timeline, serialize_hazard
    from .admin_service import record_audit

    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    operator = _get_user(conn, operator_id)
    if not permissions.can_supervise(operator):
        raise BizError("只有主管或管理员可以督办", 40312, 403)
    target = _get_user(conn, target_user_id)
    if target.get("status") != "active":
        raise BizError("督办对象账号未启用", 40071, 400)
    note = (note or "").strip()
    if not note:
        raise BizError("请填写督办说明", 40072, 400)
    if len(note) > config.NOTE_MAX_LEN:
        raise BizError(f"督办说明不能超过 {config.NOTE_MAX_LEN} 字", 40072, 400)

    ts = now_iso()
    acc: Optional[Dict[str, Any]] = None
    if request_accountability:
        # 服务端校验：只有主管（is_supervisor）才能被申请问责
        if not permissions.is_supervisor(target):
            raise BizError("只能对主管发起问责", 40073, 400)
        reason = (accountability_reason or "").strip() or note
        if len(reason) > config.NOTE_MAX_LEN:
            raise BizError(f"问责原因不能超过 {config.NOTE_MAX_LEN} 字", 40074, 400)
        direct = permissions.is_super(operator)
        status = "confirmed" if direct else "pending"
        cur = conn.execute(
            "INSERT INTO accountability_records (hazard_id, target_user_id, target_name, reason, status, "
            "requested_by, requested_by_name, confirmed_by, confirmed_by_name, confirmed_at, decision_note, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (hazard_id, target["id"], target["name"], reason, status,
             operator["id"], operator["name"],
             operator["id"] if direct else None,
             operator["name"] if direct else "",
             ts if direct else None,
             "超管直接确认" if direct else "", ts),
        )
        acc_id = int(cur.lastrowid)
        acc = _record_dict(conn, acc_id)
        record_audit(
            conn, operator["id"],
            "accountability.decide" if direct else "accountability.request",
            "accountability", acc_id,
            {"record_id": acc_id, "hazard_id": hazard_id, "status": status,
             "reason": reason, "direct": direct},
        )

    content = f"督办提醒：{target['name']}，{note}" + ("（已申请问责）" if request_accountability else "")
    add_timeline(conn, hazard_id, operator["id"], operator["name"], "supervise", content,
                 {"target_user_id": target["id"], "target_name": target["name"], "note": note,
                  "request_accountability": bool(request_accountability),
                  "accountability_id": acc["id"] if acc else None}, ts)

    ncontent = f"督办提醒：{row['code']}「{row['title']}」——{note}（来自 {operator['name']}）"
    add_notification(conn, target["id"], hazard_id, "supervise", ncontent)

    record_audit(conn, operator["id"], "hazard.supervise", "hazard", hazard_id,
                 {"target_user_id": target["id"], "target_name": target["name"], "note": note,
                  "request_accountability": bool(request_accountability),
                  "accountability_id": acc["id"] if acc else None})

    return {
        "hazard": serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True),
        "notification": {"user_id": target["id"], "type": "supervise", "content": ncontent},
        "accountability": acc,
    }


def list_accountability(conn, status: Optional[str] = None) -> List[Dict[str, Any]]:
    """问责记录列表（可按状态筛选），附 hazard_code / hazard_title。"""
    if status:
        if status not in _ACCOUNTABILITY_STATUSES:
            raise BizError("问责状态不合法", 40075, 400)
        rows = conn.execute(
            "SELECT * FROM accountability_records WHERE status = ? ORDER BY id DESC", (status,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM accountability_records ORDER BY id DESC").fetchall()
    return [_with_hazard(conn, dict(r)) for r in rows]


def decide_accountability(conn, record_id: int, operator_id: int, approve: bool,
                          note: str) -> Dict[str, Any]:
    """超管确认/否决待处理问责记录；确认时通知 target。"""
    from . import permissions
    from .impl import add_notification
    from .admin_service import record_audit

    database.begin_immediate(conn)
    operator = _get_user(conn, operator_id)
    if not permissions.can_confirm_accountability(operator):
        raise BizError("仅超级管理员可以确认问责", 40313, 403)
    rec = conn.execute("SELECT * FROM accountability_records WHERE id = ?", (record_id,)).fetchone()
    if rec is None:
        raise BizError("问责记录不存在", 40405, 404)
    if rec["status"] != "pending":
        raise BizError("该问责记录已处理", 40909, 409)
    note = (note or "").strip()
    if len(note) > config.NOTE_MAX_LEN:
        raise BizError(f"处理意见不能超过 {config.NOTE_MAX_LEN} 字", 40076, 400)
    status = "confirmed" if approve else "waived"
    ts = now_iso()
    conn.execute(
        "UPDATE accountability_records SET status = ?, confirmed_by = ?, confirmed_by_name = ?, "
        "confirmed_at = ?, decision_note = ? WHERE id = ?",
        (status, operator["id"], operator["name"], ts, note, record_id),
    )
    hz = conn.execute("SELECT code, title FROM hazards WHERE id = ?", (rec["hazard_id"],)).fetchone()
    record_audit(conn, operator["id"], "accountability.decide", "accountability", record_id,
                 {"record_id": record_id, "hazard_id": rec["hazard_id"], "status": status,
                  "note": note})
    if approve:
        hcode = hz["code"] if hz is not None else f"#{rec['hazard_id']}"
        htitle = hz["title"] if hz is not None else ""
        content = (f"问责确认：{hcode}「{htitle}」——{rec['reason']}"
                   + (f"（处理意见：{note}）" if note else ""))
        add_notification(conn, rec["target_user_id"], rec["hazard_id"], "supervise", content)
    return _record_dict(conn, record_id)


def overdue_supervision(conn, actor_id: Optional[int] = None) -> Dict[str, Any]:
    """reviewing 且已过 deadline 的事件；给 active 主管发 supervise 提醒（24h 去重）。"""
    from .impl import add_notification
    from .admin_service import record_audit

    database.begin_immediate(conn)
    now_dt = now()
    ts = now_iso()
    since = iso(now_dt - timedelta(hours=24))
    sups = conn.execute(
        "SELECT id, name FROM users WHERE is_supervisor = 1 AND status = 'active' ORDER BY id ASC"
    ).fetchall()
    sup_names = [s["name"] for s in sups]
    rows = conn.execute(
        "SELECT * FROM hazards WHERE status = 'reviewing' ORDER BY deadline_at ASC, id ASC"
    ).fetchall()
    items: List[Dict[str, Any]] = []
    notified = 0
    for r in rows:
        try:
            deadline = parse_iso(r["deadline_at"])
        except Exception:  # noqa: BLE001 - 损坏的时限跳过
            continue
        if deadline > now_dt:
            continue
        overdue_hours = round((now_dt - deadline).total_seconds() / 3600, 1)
        items.append({
            "id": r["id"],
            "code": r["code"],
            "title": r["title"],
            "status": r["status"],
            "deadline_at": r["deadline_at"],
            "overdue_hours": overdue_hours,
            "department": r["department"],
            "assignee_id": r["assignee_id"],
            "assignee_name": r["assignee_name"],
            "supervisors": sup_names,
        })
        content = f"督办提醒：{r['code']}「{r['title']}」{_OVERDUE_MARK} {overdue_hours} 小时，请尽快督办验收"
        sent_ids: List[int] = []
        for s in sups:
            exists = conn.execute(
                "SELECT 1 FROM notifications WHERE user_id = ? AND hazard_id = ? AND type = 'supervise' "
                "AND content LIKE ? AND created_at >= ? LIMIT 1",
                (s["id"], r["id"], f"%{_OVERDUE_MARK}%", since),
            ).fetchone()
            if exists is not None:
                continue
            add_notification(conn, s["id"], r["id"], "supervise", content)
            notified += 1
            sent_ids.append(int(s["id"]))
        if sent_ids:
            record_audit(conn, actor_id, "hazard.supervise_remind", "hazard", r["id"],
                         {"code": r["code"], "overdue_hours": overdue_hours,
                          "supervisor_ids": sent_ids, "count": len(sent_ids)})
    return {"generated_at": ts, "total": len(items), "notified": notified, "items": items}
