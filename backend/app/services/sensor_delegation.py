"""传感器阈值权限的有限转授（结构化申请表 + 超管审批）。

规则：
- 只有已获直接阈值授权的启用部门主管可向同部门、manager_id 明确的直属普通员工申请；
- 超管审批（不可自审）；申请人只能撤回 pending；超管可驳回 pending 或撤销 approved；
- 员工授权期间只获得传感器查看/历史与单字段阈值 PATCH，不可继续转授；
- 身份、部门、直属关系或主管阈值权变化时，触发器级联把 pending/approved 置为
  invalidated 并移除员工权限；恢复身份不会自动恢复授权。
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from .. import database
from ..core.errors import BizError
from . import audit_service, permissions

PREFIX = database.SENSOR_THRESHOLD_ACCESS_PREFIX
DELEGATION_STATUSES = ("pending", "approved", "rejected", "withdrawn", "revoked", "invalidated")


def _now() -> str:
    return database.now_iso()


def _get_user_row(conn, user_id: Any):
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    return conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def has_direct_grant(conn, user_id: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM app_config WHERE key = ? AND value = '1'",
        (PREFIX + str(user_id),),
    ).fetchone() is not None


def is_granted_supervisor(conn, user: Any) -> bool:
    return bool(
        user and user.get("status") == "active"
        and str(user.get("role") or "") == "admin"
        and not permissions.is_super(user) and not permissions.is_admin(user)
        and permissions.is_supervisor(user)
        and has_direct_grant(conn, int(user["id"]))
    )


def _delegation_select(conn, where: str = "", params: List[Any] = None):
    sql = (
        "SELECT d.*, COALESCE(a.name, '') AS applicant_name, "
        "COALESCE(a.username, '') AS applicant_username, "
        "COALESCE(t.name, '') AS target_name, COALESCE(t.username, '') AS target_username "
        "FROM sensor_threshold_delegations d "
        "LEFT JOIN users a ON a.id = d.applicant_id "
        "LEFT JOIN users t ON t.id = d.target_user_id "
    )
    if where:
        sql += where + " "
    sql += "ORDER BY d.id DESC"
    return conn.execute(sql, params or []).fetchall()


def _delegation_dict(row: Any) -> Dict[str, Any]:
    d = dict(row)
    return {
        "id": int(d["id"]),
        "applicant_id": int(d["applicant_id"]),
        "applicant_name": str(d.get("applicant_name") or ""),
        "applicant_username": str(d.get("applicant_username") or ""),
        "target_user_id": int(d["target_user_id"]),
        "target_name": str(d.get("target_name") or ""),
        "target_username": str(d.get("target_username") or ""),
        "dept": str(d.get("dept") or ""),
        "status": str(d.get("status") or ""),
        "note": str(d.get("note") or ""),
        "decided_by": int(d["decided_by"]) if d.get("decided_by") is not None else None,
        "decided_by_name": str(d.get("decided_by_name") or ""),
        "decided_at": d.get("decided_at"),
        "created_at": str(d.get("created_at") or ""),
        "updated_at": str(d.get("updated_at") or ""),
    }


def _get_delegation(conn, delegation_id: Any) -> Dict[str, Any]:
    try:
        did = int(delegation_id)
    except (TypeError, ValueError):
        raise BizError("转授申请不存在", 40408, 404)
    rows = _delegation_select(conn, "WHERE d.id = ?", [did])
    if not rows:
        raise BizError("转授申请不存在", 40408, 404)
    return _delegation_dict(rows[0])


def _active_delegation_for_target(conn, applicant_id: int, target_id: int):
    return conn.execute(
        "SELECT id, status FROM sensor_threshold_delegations "
        "WHERE applicant_id = ? AND target_user_id = ? AND status IN ('pending','approved') "
        "ORDER BY CASE status WHEN 'approved' THEN 0 ELSE 1 END, id DESC LIMIT 1",
        (applicant_id, target_id),
    ).fetchone()


def _audit(conn, actor: Any, action: str, delegation_id: int, detail: Dict[str, Any]) -> None:
    audit_service.record_audit(
        conn, int(actor["id"]), action, "sensor_threshold_delegation", delegation_id, detail,
        actor_name=str(actor.get("name") or ""), actor_dept=str(actor.get("dept") or ""),
    )


def _target_payload(row: Any, status: str, delegation_id: Optional[int]) -> Dict[str, Any]:
    return {
        "id": int(row["id"]), "name": str(row.get("name") or ""),
        "username": str(row.get("username") or ""), "dept": str(row.get("dept") or ""),
        "role_label": "普通员工", "manager_id": row.get("manager_id"),
        "delegation_status": status, "delegation_id": delegation_id,
    }


def build_access(conn, actor: Any) -> Dict[str, Any]:
    if not permissions.can_view_sensors(actor, conn):
        raise BizError("无传感器查看权限", 40300, 403)
    super_ = permissions.is_super(actor)
    admin_ = permissions.is_admin(actor)
    supervisor_ = permissions.is_supervisor(actor) and not super_ and not admin_
    can_request = is_granted_supervisor(conn, actor)
    accounts: List[Dict[str, Any]] = []
    if super_:
        rows = conn.execute(
            "SELECT * FROM users WHERE status = 'active' AND role = 'admin' "
            "ORDER BY is_admin DESC, id ASC"
        ).fetchall()
        for row in rows:
            user = dict(row)
            if permissions.sensor_threshold_target(user):
                accounts.append({
                    "id": int(user["id"]), "name": str(user.get("name") or ""),
                    "username": str(user.get("username") or ""),
                    "dept": str(user.get("dept") or ""),
                    "role_label": "管理员" if permissions.is_admin(user) else "部门主管",
                    "granted": has_direct_grant(conn, int(user["id"])),
                })

    targets: List[Dict[str, Any]] = []
    if can_request:
        rows = conn.execute(
            "SELECT * FROM users WHERE status = 'active' AND role IN ('reporter','agent') "
            "AND is_super = 0 AND is_admin = 0 AND is_supervisor = 0 AND is_reviewer = 0 "
            "AND dept = ? AND manager_id = ? ORDER BY id ASC",
            (str(actor.get("dept") or ""), int(actor["id"])),
        ).fetchall()
        for row in rows:
            user = dict(row)
            if not permissions.is_active_ordinary_employee(user):
                continue
            active = _active_delegation_for_target(conn, int(actor["id"]), int(user["id"]))
            if active is None:
                targets.append(_target_payload(user, "none", None))
            else:
                status = "granted" if active["status"] == "approved" else "pending"
                targets.append(_target_payload(user, status, int(active["id"])))

    if super_:
        delegations = [_delegation_dict(r) for r in _delegation_select(conn)]
    elif supervisor_:
        delegations = [_delegation_dict(r) for r in _delegation_select(
            conn, "WHERE d.applicant_id = ?", [int(actor["id"])])]
    elif permissions.is_active_ordinary_employee(actor):
        delegations = [_delegation_dict(r) for r in _delegation_select(
            conn, "WHERE d.target_user_id = ?", [int(actor["id"])])]
    else:
        delegations = []

    return {
        "can_edit": permissions.can_edit_sensor_threshold(conn, actor),
        "can_grant": super_,
        "can_create_delete": permissions.can_create_delete_sensors(actor),
        "can_request_delegation": can_request,
        "can_review_delegation": super_,
        "accounts": accounts,
        "delegation_targets": targets,
        "delegations": delegations,
    }


def list_delegations(conn, actor: Any) -> List[Dict[str, Any]]:
    if not permissions.can_view_sensors(actor, conn):
        raise BizError("无传感器查看权限", 40300, 403)
    super_ = permissions.is_super(actor)
    admin_ = permissions.is_admin(actor)
    supervisor_ = permissions.is_supervisor(actor) and not super_ and not admin_
    if super_:
        rows = _delegation_select(conn)
    elif supervisor_:
        rows = _delegation_select(conn, "WHERE d.applicant_id = ?", [int(actor["id"])])
    elif permissions.is_active_ordinary_employee(actor):
        rows = _delegation_select(conn, "WHERE d.target_user_id = ?", [int(actor["id"])])
    else:
        rows = []
    return [_delegation_dict(r) for r in rows]


def create_delegation(conn, actor: Any, target_user_id: int) -> Dict[str, Any]:
    if not is_granted_supervisor(conn, actor):
        raise BizError("仅已获阈值授权的部门主管可以申请转授", 40300, 403)
    target_row = _get_user_row(conn, target_user_id)
    if target_row is None:
        raise BizError("用户不存在", 40401, 404)
    target = dict(target_row)
    if (not permissions.is_active_ordinary_employee(target)
            or str(target.get("dept") or "") != str(actor.get("dept") or "")
            or target.get("manager_id") is None
            or int(target.get("manager_id")) != int(actor["id"])):
        raise BizError("只能向同部门启用的直属普通员工申请转授", 40028, 400)
    existing = conn.execute(
        "SELECT id, status FROM sensor_threshold_delegations "
        "WHERE target_user_id = ? AND status IN ('pending','approved') LIMIT 1",
        (int(target["id"]),),
    ).fetchone()
    if existing is not None or has_direct_grant(conn, int(target["id"])):
        raise BizError("该员工已有待审申请或已生效的阈值授权，请勿重复申请", 40029, 400)
    now = _now()
    try:
        cur = conn.execute(
            "INSERT INTO sensor_threshold_delegations "
            "(applicant_id, target_user_id, dept, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'pending', ?, ?)",
            (int(actor["id"]), int(target["id"]), str(actor.get("dept") or ""), now, now),
        )
    except sqlite3.IntegrityError:
        raise BizError("该员工已有待审申请或已生效的阈值授权，请勿重复申请", 40029, 400)
    did = int(cur.lastrowid)
    _audit(conn, actor, "sensor_threshold_delegation.request", did, {
        "applicant_id": int(actor["id"]), "target_user_id": int(target["id"]),
        "dept": str(actor.get("dept") or ""), "status": "pending",
    })
    return _get_delegation(conn, did)


def withdraw_delegation(conn, actor: Any, delegation_id: int) -> Dict[str, Any]:
    row = _get_delegation(conn, delegation_id)
    if int(row["applicant_id"]) != int(actor["id"]):
        raise BizError("只能撤回本人提交的转授申请", 40300, 403)
    if row["status"] != "pending":
        raise BizError("只有待审申请可以撤回", 40030, 400)
    conn.execute(
        "UPDATE sensor_threshold_delegations SET status = 'withdrawn', updated_at = ? "
        "WHERE id = ? AND status = 'pending'", (_now(), int(row["id"])),
    )
    _audit(conn, actor, "sensor_threshold_delegation.withdraw", int(row["id"]), {
        "applicant_id": int(row["applicant_id"]), "target_user_id": int(row["target_user_id"]),
        "dept": row["dept"], "status": "withdrawn",
    })
    return _get_delegation(conn, int(row["id"]))


def decide_delegation(conn, actor: Any, delegation_id: int, approve: bool, note: str = "") -> Dict[str, Any]:
    if not permissions.is_super(actor):
        raise BizError("仅超级管理员可以审批阈值转授申请", 40300, 403)
    row = _get_delegation(conn, delegation_id)
    if int(row["applicant_id"]) == int(actor["id"]):
        raise BizError("不能审批本人提交的转授申请", 40300, 403)
    if row["status"] != "pending":
        raise BizError("该转授申请已处理", 40030, 400)
    note = str(note or "").strip()
    now = _now()
    if approve:
        applicant_row = _get_user_row(conn, row["applicant_id"])
        target_row = _get_user_row(conn, row["target_user_id"])
        applicant = dict(applicant_row) if applicant_row is not None else None
        target = dict(target_row) if target_row is not None else None
        if (not is_granted_supervisor(conn, applicant) or target is None
                or not permissions.is_active_ordinary_employee(target)
                or str(target.get("dept") or "") != str(applicant.get("dept") or "")
                or target.get("manager_id") is None
                or int(target.get("manager_id")) != int(row["applicant_id"])):
            raise BizError("申请人与被授权人的关系或权限已变化，请重新申请", 40030, 400)
        conn.execute(
            "INSERT INTO app_config (key, value, updated_at) VALUES (?, '1', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = '1', updated_at = excluded.updated_at",
            (PREFIX + str(row["target_user_id"]), now),
        )
        new_status = "approved"
        action = "sensor_threshold_delegation.approve"
    else:
        new_status = "rejected"
        action = "sensor_threshold_delegation.reject"
    conn.execute(
        "UPDATE sensor_threshold_delegations SET status = ?, note = ?, decided_by = ?, "
        "decided_by_name = ?, decided_at = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
        (new_status, note, int(actor["id"]), str(actor.get("name") or ""), now, now, int(row["id"])),
    )
    _audit(conn, actor, action, int(row["id"]), {
        "applicant_id": int(row["applicant_id"]), "target_user_id": int(row["target_user_id"]),
        "dept": row["dept"], "status": new_status,
    })
    return _get_delegation(conn, int(row["id"]))


def revoke_delegation(conn, actor: Any, delegation_id: int) -> Dict[str, Any]:
    if not permissions.is_super(actor):
        raise BizError("仅超级管理员可以撤销阈值转授", 40300, 403)
    row = _get_delegation(conn, delegation_id)
    if row["status"] != "approved":
        raise BizError("只有已生效的转授权可以撤销", 40030, 400)
    conn.execute("DELETE FROM app_config WHERE key = ?", (PREFIX + str(row["target_user_id"]),))
    conn.execute(
        "UPDATE sensor_threshold_delegations SET status = 'revoked', updated_at = ? "
        "WHERE id = ? AND status = 'approved'", (_now(), int(row["id"])),
    )
    _audit(conn, actor, "sensor_threshold_delegation.revoke", int(row["id"]), {
        "applicant_id": int(row["applicant_id"]), "target_user_id": int(row["target_user_id"]),
        "dept": row["dept"], "status": "revoked",
    })
    return _get_delegation(conn, int(row["id"]))


def revoke_effective_for_target(conn, actor: Any, target_user_id: int) -> Optional[Dict[str, Any]]:
    """超管通过 PUT {granted:false} 撤销员工已生效转授；无则返回 None。"""
    row = conn.execute(
        "SELECT id FROM sensor_threshold_delegations "
        "WHERE target_user_id = ? AND status = 'approved' ORDER BY id DESC LIMIT 1",
        (int(target_user_id),),
    ).fetchone()
    if row is None:
        return None
    return revoke_delegation(conn, actor, int(row["id"]))


def affected_for_applicant(conn, applicant_id: int) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT id, applicant_id, target_user_id, dept, status FROM sensor_threshold_delegations "
        "WHERE applicant_id = ? AND status IN ('pending','approved')", (int(applicant_id),),
    ).fetchall()]


def audit_invalidated(conn, actor: Any, rows: List[Dict[str, Any]], reason: str) -> None:
    for row in rows:
        _audit(conn, actor, "sensor_threshold_delegation.invalidate", int(row["id"]), {
            "applicant_id": int(row["applicant_id"]), "target_user_id": int(row["target_user_id"]),
            "dept": row["dept"], "status": "invalidated", "reason": reason,
        })
