"""权限口径集中定义：账号层级（超管 / 管理员 / 主管 / 复核员）与动态复核归属。

账号模型（users 表）：
- ``role='admin'`` 用 ``is_super``（超级管理员）、``is_admin``（非超管的管理员）、
  ``is_supervisor``（主管 · 部门负责人）、``is_reviewer``（复核员）细分；
- ``role='agent'`` 是处置人；``role='reporter'`` 是上报人（含上报人/老师）。

账号层级：超级管理员 > 管理员（is_admin）> 部门主管（is_supervisor）> 部门员工/上报人；
复核员是独立附加身份（可叠加）。账号数据范围：
- 超管：全部账号；
- 管理员：所有非超管账号（可管理主管/复核员/员工，不能管理超管或其他管理员）；
- 主管部门：本部门账号（可管理本部门非管理身份员工，不能管理自己/主管/管理员/复核员）。

核心口径（用户已确认）：
- 整改验收（review_hazard）：只有主管或管理员（is_super / is_supervisor）可以；处置人、纯复核员不可。
  新增管理员（is_admin）同样具备主管/管理员的验收、派单、督办、查看问责能力（is_manager 包含 is_admin）。
- 派单 / 退回：只有主管或管理员；复核员不可。
- 复核处理（复核队列 list / decide）：
  - 存在启用复核员（users.is_reviewer=1 且 status='active'）→ 由复核员处理，主管不处理；
  - 不存在启用复核员 → 由主管处理；
  - 超管（is_super）始终兜底。
- 发起复核请求：非纯复核员均可（纯复核员 = is_reviewer=1 且非 is_super）；主管/管理员/上报人/处置人可以。
- 账号管理：超管（全部，含授予 is_admin）、管理员（非超管账号）、主管（本部门普通员工）；
  配置 / 模型提供方管理：只有 is_super；审计 / 报表：超管 / 管理员 / 主管（主管按部门范围）。
- 调整优先级 / 督办提醒（含申请问责）：与派单同口径（is_super / is_supervisor）；
  查看问责记录与督办超时列表：is_super 或 is_supervisor；确认/否决问责：仅 is_super。

本模块只做纯读判断（不写库），供 auth_service 计算对外 permissions 字段、
routers 与 services 的鉴权函数共用同一套口径，避免各处写死不一致。
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, Mapping, Optional

from ..database import SENSOR_THRESHOLD_ACCESS_PREFIX

# 复核处理 / 复核队列 / 复核决策的“无权限”业务错误码（沿用原 admin 路由的 40320）
REVIEW_FORBIDDEN_CODE = 40320

_FLAG_KEYS = ("is_super", "is_supervisor", "is_reviewer")


def _flag(user: Optional[Mapping[str, Any]], key: str) -> bool:
    """把 users 表的 0/1 或 bool 统一成 bool。"""
    if not user:
        return False
    return bool(user.get(key))


def is_super(user: Optional[Mapping[str, Any]]) -> bool:
    return _flag(user, "is_super")


def is_admin(user: Optional[Mapping[str, Any]]) -> bool:
    """非超管的校级管理员（is_admin=1，role 仍为 admin）。"""
    return _flag(user, "is_admin")


def is_supervisor(user: Optional[Mapping[str, Any]]) -> bool:
    return _flag(user, "is_supervisor")


def is_reviewer(user: Optional[Mapping[str, Any]]) -> bool:
    return _flag(user, "is_reviewer")


def is_manager(user: Optional[Mapping[str, Any]]) -> bool:
    """超管 / 管理员 / 主管：可验收、派单、退回、督办、看审计/报表。"""
    return is_super(user) or is_admin(user) or is_supervisor(user)


def is_pure_reviewer(user: Optional[Mapping[str, Any]]) -> bool:
    """纯复核员：is_reviewer=1 且非超管（超管始终保留最高权限兜底）。"""
    return is_reviewer(user) and not is_super(user)


def can_verify(user: Optional[Mapping[str, Any]]) -> bool:
    """整改验收（pass/reject）：主管或超管；处置人与纯复核员不可。"""
    return is_manager(user)


def can_dispatch(user: Optional[Mapping[str, Any]]) -> bool:
    """人工派单 / 改派 / 退回补充：主管或超管；复核员不可。"""
    return is_manager(user)


def can_set_priority(user: Optional[Mapping[str, Any]]) -> bool:
    """调整事件优先级：与派单同口径（主管或超管）。"""
    return can_dispatch(user)


def can_supervise(user: Optional[Mapping[str, Any]]) -> bool:
    """发起督办提醒（含申请问责）：与派单同口径（主管或超管）。"""
    return can_dispatch(user)


def can_view_accountability(user: Optional[Mapping[str, Any]]) -> bool:
    """查看问责记录 / 督办超时列表：超管或主管。"""
    return is_manager(user)


def can_confirm_accountability(user: Optional[Mapping[str, Any]]) -> bool:
    """确认/否决问责记录：仅超管。"""
    return is_super(user)


def can_request_review(user: Optional[Mapping[str, Any]]) -> bool:
    """发起复核请求：非纯复核员均可（上报人/处置人/主管/管理员）。"""
    if not user:
        return False
    return not is_pure_reviewer(user)


def reviewer_active(conn) -> bool:
    """是否存在启用复核员（is_reviewer=1 且 status='active'）。"""
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM users WHERE is_reviewer = 1 AND status = 'active'"
    ).fetchone()
    return bool(row and int(row["c"]) > 0)


def can_review_decide(conn, user: Optional[Mapping[str, Any]]) -> bool:
    """复核队列查看 / 复核决策：超管兜底；有启用复核员→仅复核员；否则→主管。"""
    if not user:
        return False
    if is_super(user):
        return True
    if reviewer_active(conn):
        return is_reviewer(user)
    return is_supervisor(user)


def can_view_audit(user: Optional[Mapping[str, Any]]) -> bool:
    """审计 / 报表：超管、管理员或主管（主管仅本部门范围）。"""
    return is_manager(user)


def is_active_ordinary_employee(user: Optional[Mapping[str, Any]]) -> bool:
    """启用、无管理/复核身份的普通员工（可接收主管转授阈值权）。"""
    return bool(
        user and user.get("status") == "active"
        and str(user.get("role") or "") in ("reporter", "agent")
        and not any(_flag(user, k) for k in ("is_super", "is_admin", "is_supervisor", "is_reviewer"))
    )


def can_view_sensors(user: Optional[Mapping[str, Any]], conn=None) -> bool:
    """传感器列表/历史：管理层；员工仅在有效阈值转授期间可见。"""
    if not user:
        return False
    if is_manager(user):
        return True
    return conn is not None and can_edit_sensor_threshold(conn, user)


def can_manage_sensors(user: Optional[Mapping[str, Any]]) -> bool:
    """传感器常规管理（不含阈值）：仅超管或管理员。"""
    return is_super(user) or is_admin(user)


def can_create_delete_sensors(user: Optional[Mapping[str, Any]]) -> bool:
    """新增/删除传感器：超管、管理员或部门主管；不含普通编辑/模拟。"""
    return bool(
        user and user.get("status") == "active"
        and (is_super(user) or is_admin(user) or is_supervisor(user))
    )


def sensor_threshold_target(user: Mapping[str, Any]) -> bool:
    """只允许给启用的非超管管理员或部门主管下放阈值修改权。"""
    return (user.get("status") == "active" and user.get("role") == "admin"
            and not is_super(user) and (is_admin(user) or is_supervisor(user)))


def can_edit_sensor_threshold(conn, user: Mapping[str, Any]) -> bool:
    """按当前事务内的授权判断，不复用登录时的能力快照。"""
    if not user:
        return False
    if is_super(user):
        return user.get("status") == "active"
    if not sensor_threshold_target(user):
        # 员工只有在有效转授期间可以单改阈值；主管/管理员仍走直接授权。
        if not is_active_ordinary_employee(user) or user.get("manager_id") is None:
            return False
        try:
            row = conn.execute(
                "SELECT 1 FROM sensor_threshold_delegations d "
                "JOIN users a ON a.id = d.applicant_id "
                "WHERE d.target_user_id = ? AND d.status = 'approved' "
                "AND d.dept = ? AND a.status = 'active' AND a.role = 'admin' "
                "AND a.is_super = 0 AND a.is_admin = 0 AND a.is_supervisor = 1 "
                "AND a.dept = ? AND ? = a.id "
                "AND EXISTS (SELECT 1 FROM app_config c WHERE c.key = ? || a.id AND c.value = '1') "
                "AND EXISTS (SELECT 1 FROM app_config c2 WHERE c2.key = ? || d.target_user_id "
                "AND c2.value = '1') LIMIT 1",
                (user["id"], user.get("dept") or "", user.get("dept") or "",
                 user["manager_id"], SENSOR_THRESHOLD_ACCESS_PREFIX,
                 SENSOR_THRESHOLD_ACCESS_PREFIX),
            ).fetchone()
        except sqlite3.OperationalError:
            return False
        return row is not None
    return conn.execute(
        "SELECT 1 FROM app_config WHERE key = ? AND value = '1'",
        (SENSOR_THRESHOLD_ACCESS_PREFIX + str(user["id"]),),
    ).fetchone() is not None


def can_view_all_audit(user: Optional[Mapping[str, Any]]) -> bool:
    """全量审计：超管或管理员。"""
    return is_super(user) or is_admin(user)


def can_manage_users(user: Optional[Mapping[str, Any]]) -> bool:
    """账号管理入口：超管 / 管理员 / 主管。"""
    return is_super(user) or is_admin(user) or is_supervisor(user)


def can_manage_all_users(user: Optional[Mapping[str, Any]]) -> bool:
    """管理全部账号（管理员仍不能管理超管/其他管理员）：超管或管理员。"""
    return is_super(user) or is_admin(user)


def can_manage_supervisors(user: Optional[Mapping[str, Any]]) -> bool:
    """可管理主管账号：超管或管理员。"""
    return is_super(user) or is_admin(user)


def can_manage_department_users(user: Optional[Mapping[str, Any]]) -> bool:
    """可管理本部门账号：主管为 True；超管/管理员也具备该能力（范围更宽）。"""
    return can_manage_users(user)


def account_scope(user: Optional[Mapping[str, Any]]) -> str:
    """账号列表/管理范围：all（超管/管理员）、department（主管）、none。"""
    if is_super(user) or is_admin(user):
        return "all"
    if is_supervisor(user):
        return "department"
    return "none"


def audit_scope_mode(user: Optional[Mapping[str, Any]]) -> str:
    """审计可见范围：all（超管/管理员）、department（主管）、none。"""
    if can_view_all_audit(user):
        return "all"
    if is_supervisor(user):
        return "department"
    return "none"


def account_level(user: Optional[Mapping[str, Any]]) -> str:
    """账号层级（稳定优先级）：super_admin > admin > supervisor > reviewer > agent > reporter。"""
    if not user:
        return "reporter"
    if is_super(user):
        return "super_admin"
    if is_admin(user):
        return "admin"
    if is_supervisor(user):
        return "supervisor"
    if is_reviewer(user):
        return "reviewer"
    if str(user.get("role") or "") == "agent":
        return "agent"
    return "reporter"


def can_view_user(actor: Optional[Mapping[str, Any]], target: Optional[Mapping[str, Any]]) -> bool:
    """当前操作人能否在账号管理列表中看到目标账号（范围与 GET /admin/users 一致）。"""
    if not actor or not target:
        return False
    if is_super(actor):
        return True
    if is_admin(actor):
        return not is_super(target)
    if is_supervisor(actor):
        if int(actor.get("id") or 0) == int(target.get("id") or 0):
            return True
        return str(actor.get("dept") or "") == str(target.get("dept") or "")
    return False


def can_manage_target(actor: Optional[Mapping[str, Any]], target: Optional[Mapping[str, Any]]) -> bool:
    """当前操作人能否管理（编辑/重置密码/启停/删除）目标账号。"""
    if not actor or not target:
        return False
    if int(actor.get("id") or 0) == int(target.get("id") or 0):
        return False  # 任何人（含超管）都不能通过账号管理接口修改/删除自己的账号
    if is_super(actor):
        return True
    if is_admin(actor):
        return not is_super(target) and not is_admin(target)
    if is_supervisor(actor):
        if int(actor.get("id") or 0) == int(target.get("id") or 0):
            return False
        if is_super(target) or is_admin(target) or is_supervisor(target) or is_reviewer(target):
            return False
        if str(target.get("role") or "") == "admin":
            return False
        return str(actor.get("dept") or "") == str(target.get("dept") or "")
    return False


def auditable_actor_ids(conn, actor: Mapping[str, Any]) -> list[int]:
    """主管的审计可见操作人集合（去重、含停用账号）：

    自己 + 本部门非管理身份员工（排除超管/管理员/主管）+ manager_id 树下属
    （仅保留本部门且非管理身份者；不包含其他部门、其他主管、超管/管理员）。
    复核员不视为管理身份，若在本部门则纳入。
    """
    actor_id = int(actor.get("id") or 0)
    actor_dept = str(actor.get("dept") or "")
    rows = conn.execute(
        "SELECT id, dept, role, is_super, is_admin, is_supervisor, manager_id FROM users"
    ).fetchall()
    by_id = {int(r["id"]): r for r in rows}
    children: Dict[int, list[int]] = {}
    for r in rows:
        mid = r["manager_id"]
        if mid is not None:
            children.setdefault(int(mid), []).append(int(r["id"]))

    def _eligible(r) -> bool:
        return (
            int(r["id"]) != actor_id
            and str(r["dept"] or "") == actor_dept
            and not bool(r["is_super"])
            and not bool(r["is_admin"])
            and not bool(r["is_supervisor"])
        )

    allowed = {actor_id}
    for r in rows:
        if _eligible(r):
            allowed.add(int(r["id"]))
    # manager_id 树下属（BFS，防环）：仅纳入本部门非管理身份账号
    queue = list(children.get(actor_id, []))
    seen: set[int] = set()
    while queue:
        uid = queue.pop(0)
        if uid in seen:
            continue
        seen.add(uid)
        r = by_id.get(uid)
        if r is None:
            continue
        if _eligible(r):
            allowed.add(uid)
        queue.extend(children.get(uid, []))
    return sorted(allowed)


def audit_scope(conn, actor: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """审计查询范围：超管/管理员=all；主管=department（actor_ids 白名单）；其余=None。"""
    if not actor:
        return None
    if can_view_all_audit(actor):
        return {"mode": "all", "actor_ids": []}
    if is_supervisor(actor):
        return {"mode": "department", "actor_ids": auditable_actor_ids(conn, actor)}
    return None


def review_owner(conn) -> str:
    """复核归属：存在启用复核员→'reviewer'，否则→'supervisor'。"""
    return "reviewer" if reviewer_active(conn) else "supervisor"


def permissions_for(conn, user: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """计算对外暴露的 permissions 字典（登录 / auth/me / 鉴权上下文共用）。"""
    active = reviewer_active(conn)
    if not user:
        return {
            "can_manage_users": False,
            "can_manage_all_users": False,
            "can_manage_supervisors": False,
            "can_manage_department_users": False,
            "account_scope": "none",
            "can_manage_config": False,
            "can_view_audit": False,
            "can_view_all_audit": False,
            "audit_scope": "none",
            "can_view_reports": False,
            "can_verify": False,
            "can_dispatch": False,
            "can_set_priority": False,
            "can_supervise": False,
            "can_view_accountability": False,
            "can_confirm_accountability": False,
            "can_view_sensors": False,
            "can_manage_sensors": False,
            "can_create_delete_sensors": False,
            "can_edit_sensor_threshold": False,
            "can_review_decide": False,
            "can_request_review": False,
            "reviewer_active": active,
            "review_owner": "reviewer" if active else "supervisor",
        }
    super_ = is_super(user)
    admin = is_admin(user)
    supervisor = is_supervisor(user)
    manager = super_ or admin or supervisor
    return {
        "can_manage_users": can_manage_users(user),
        "can_manage_all_users": can_manage_all_users(user),
        "can_manage_supervisors": can_manage_supervisors(user),
        "can_manage_department_users": can_manage_department_users(user),
        "account_scope": account_scope(user),
        "can_manage_config": super_,
        "can_view_audit": can_view_audit(user),
        "can_view_all_audit": can_view_all_audit(user),
        "audit_scope": audit_scope_mode(user),
        "can_view_reports": manager,
        "can_verify": manager,
        "can_dispatch": manager,
        "can_set_priority": can_set_priority(user),
        "can_supervise": can_supervise(user),
        "can_view_accountability": can_view_accountability(user),
        "can_confirm_accountability": can_confirm_accountability(user),
        "can_view_sensors": can_view_sensors(user, conn),
        "can_manage_sensors": can_manage_sensors(user),
        "can_create_delete_sensors": can_create_delete_sensors(user),
        "can_edit_sensor_threshold": can_edit_sensor_threshold(conn, user),
        "can_review_decide": can_review_decide(conn, user),
        "can_request_review": can_request_review(user),
        "reviewer_active": active,
        "review_owner": "reviewer" if active else "supervisor",
    }
