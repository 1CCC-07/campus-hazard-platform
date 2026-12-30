"""管理端服务：账号认证与增删改、阈值/模型提供方配置、审计留痕、AI 疑问复核。

设计要点：
- 认证：账号+密码（见 core.security）；登录成功由 auth_service 签发并校验会话令牌。
- 权限分层：role='admin' 进一步用 is_super / is_supervisor / is_reviewer 细分；
  role='agent' 为下属机构处置人；role='reporter' 为学生/老师。
- 留痕：所有账号/配置/复核/事件流转变更写入 audit_log。
- 阈值/提供方：以 JSON 存 app_config，超管可改；未配置时用默认值。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .. import config
from ..core.errors import BizError
from ..core import security
from ..database import begin_immediate, now_iso
from . import llm_provider, permissions

# 复核撤回 / 自审回避的错误码（与既有 40320 复核权限、40020 复核已处理区分）
REVIEW_SELF_FORBIDDEN_CODE = 40321
REVIEW_WITHDRAW_FORBIDDEN_CODE = 40310
REVIEW_WITHDRAW_CONFLICT_CODE = 40910

# --- 默认阈值（超管可在管理端调整，系统有默认值） ---
DEFAULT_THRESHOLDS: Dict[str, Any] = {
    "duplicate_window_hours": config.DUPLICATE_WINDOW_HOURS,
    "duplicate_text_threshold": config.DUPLICATE_TEXT_THRESHOLD,
    "duplicate_text_threshold_same": config.DUPLICATE_TEXT_THRESHOLD_SAME,
    "high_severity_deadline_hours": 2,
    "medium_severity_deadline_hours": 8,
    "low_severity_deadline_hours": 24,
    "overdue_warn_hours": config.OVERDUE_WARN_HOURS,
    "frequent_event_count": 3,
    "frequent_event_window_days": 7,
    "sensor_cooldown_minutes": 5,
    "report_max_len": config.REPORT_MAX_LEN,
}

# ---------------------------------------------------------------------------
# 审计留痕（实现位于 audit_service；此处保留旧的 record_audit 导入路径）
# ---------------------------------------------------------------------------
from .audit_service import record_audit  # noqa: E402,F401


# ---------------------------------------------------------------------------
# 认证
# ---------------------------------------------------------------------------
def authenticate(conn, username: str, password: str) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM users WHERE username = ? AND status = 'active'", (username,)
    ).fetchone()
    if row is None or not security.verify_password(password, row["password_hash"]):
        raise BizError("账号或密码错误", 40110, 401)
    user = dict(row)
    record_audit(conn, user["id"], "login", "user", user["id"], {"username": username},
                 actor_name=user["name"])
    user.pop("password_hash", None)
    return user


# ---------------------------------------------------------------------------
# 账号管理（层级：超管 > 管理员 > 主管 > 员工；复核员独立附加身份）
# ---------------------------------------------------------------------------
_VALID_ROLES = ("reporter", "agent", "admin")
_FLAG_COLS = ("is_super", "is_admin", "is_supervisor", "is_reviewer")


def _get_user_row(conn, user_id: int):
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise BizError("用户不存在", 40401, 404)
    return row


def _public_row(row) -> Dict[str, Any]:
    d = dict(row)
    d.pop("password_hash", None)
    try:
        d["skills"] = json.loads(d.get("skills_json") or "{}")
    except Exception:  # noqa: BLE001
        d["skills"] = {}
    return d


def _decorate_user(actor: Dict[str, Any], target: Dict[str, Any]) -> Dict[str, Any]:
    # 自己永远标记为不可管理（can_manage_target 对 actor==target 恒为 False）
    target["manageable"] = permissions.can_manage_target(actor, target)
    target["account_level"] = permissions.account_level(target)
    return target


def get_user(conn, user_id: int) -> Dict[str, Any]:
    return _public_row(_get_user_row(conn, user_id))


def list_users_for_actor(conn, actor: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按操作人范围返回账号（超管全部；管理员非超管；主管本部门），附 manageable/account_level。"""
    if not permissions.can_manage_users(actor):
        raise BizError("无管理权限", 40300, 403)
    rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
    out: List[Dict[str, Any]] = []
    for row in rows:
        d = _public_row(row)
        if permissions.can_view_user(actor, d):
            out.append(_decorate_user(actor, d))
    return out


def list_users_full(conn, actor: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """兼容旧调用名；必须传入操作人（不再提供无范围全量列表）。"""
    if actor is None:
        raise BizError("请先登录", 40100, 401)
    return list_users_for_actor(conn, actor)


def account_groups(conn, actor: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按 dept 分组（空 dept 归“未分组”）；members 为组内全部可见账号，supervisors 为主管摘要。

    计数口径：user_count=len(members)，active_count=members 中 status=active 数，
    manageable_count=members 中 manageable=true 数。
    """
    users = list_users_for_actor(conn, actor)
    groups: Dict[str, Dict[str, Any]] = {}
    for u in users:
        dept = str(u.get("dept") or "").strip() or "未分组"
        g = groups.setdefault(dept, {
            "dept": dept, "supervisors": [], "members": [],
            "user_count": 0, "active_count": 0, "manageable_count": 0,
        })
        g["members"].append(u)
    out: List[Dict[str, Any]] = []
    for dept in sorted(groups.keys(), key=lambda d: (d == "未分组", d)):
        g = groups[dept]
        g["members"].sort(key=lambda x: int(x["id"]))
        g["supervisors"] = [
            {"id": m["id"], "name": m.get("name", ""), "username": m.get("username"),
             "title": m.get("title", "")}
            for m in g["members"] if permissions.is_supervisor(m)
        ]
        g["user_count"] = len(g["members"])
        g["active_count"] = sum(1 for m in g["members"] if m.get("status") == "active")
        g["manageable_count"] = sum(1 for m in g["members"] if m.get("manageable"))
        out.append(g)
    return out


def _ensure_unique_username(conn, username: str, exclude_id: Optional[int] = None) -> None:
    if not username:
        raise BizError("登录账号不能为空", 40010, 400)
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if row and (exclude_id is None or row["id"] != exclude_id):
        raise BizError("登录账号已存在", 40011, 400)


def _flag_dict(target: Dict[str, Any]) -> Dict[str, int]:
    return {k: (1 if target.get(k) else 0) for k in _FLAG_COLS}


def _is_manager_identity(target: Dict[str, Any]) -> bool:
    return any(bool(target.get(k)) for k in _FLAG_COLS)


def _deny_target(actor: Dict[str, Any], target: Dict[str, Any]) -> None:
    """目标不可管理时抛出 403 类 BizError（带明确原因）。"""
    if permissions.can_manage_target(actor, target):
        return
    if permissions.is_super(actor):
        return
    if permissions.is_admin(actor):
        raise BizError("不能修改超级管理员或其他管理员账号", 40300, 403)
    if permissions.is_supervisor(actor):
        if int(actor.get("id") or 0) == int(target.get("id") or 0):
            raise BizError("主管不能修改自己的账号", 40300, 403)
        if permissions.is_super(target) or permissions.is_admin(target) or permissions.is_supervisor(target) or permissions.is_reviewer(target):
            raise BizError("主管只能管理本部门普通员工账号", 40300, 403)
        if str(target.get("role") or "") == "admin":
            raise BizError("主管只能管理本部门普通员工账号", 40300, 403)
        if str(actor.get("dept") or "") != str(target.get("dept") or ""):
            raise BizError("主管不能管理其他部门的账号", 40300, 403)
    raise BizError("无权管理该账号", 40300, 403)


def _check_manager(conn, actor: Dict[str, Any], target_id: Optional[int],
                   manager_id: Optional[int]) -> Optional[int]:
    """校验 manager_id：存在、未越出操作人可见范围、不指向本人、不形成循环。"""
    if manager_id is None:
        return None
    try:
        mid = int(manager_id)
    except (TypeError, ValueError):
        raise BizError("上级账号不合法", 40016, 400)
    if target_id is not None and mid == int(target_id):
        raise BizError("上级账号不能是账号本人", 40015, 400)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (mid,)).fetchone()
    if row is None:
        raise BizError("上级账号不存在", 40016, 400)
    mgr = dict(row)
    if not permissions.is_super(actor) and not permissions.can_view_user(actor, mgr):
        raise BizError("上级账号超出可管理范围", 40300, 403)
    if target_id is not None:
        seen = set()
        cur = mid
        guard = 0
        while cur is not None and guard < 10000:
            guard += 1
            if int(cur) == int(target_id):
                raise BizError("上级账号设置会形成循环", 40017, 400)
            if cur in seen:
                break
            seen.add(cur)
            r = conn.execute("SELECT manager_id FROM users WHERE id = ?", (cur,)).fetchone()
            if r is None:
                break
            cur = r["manager_id"]
    return mid


def _assert_flag_permission(actor: Dict[str, Any], flags: Dict[str, int]) -> None:
    if permissions.is_super(actor):
        return
    if permissions.is_admin(actor):
        if flags.get("is_super") or flags.get("is_admin"):
            raise BizError("仅超级管理员可以授予超级管理员或管理员身份", 40300, 403)
        return
    if permissions.is_supervisor(actor):
        if any(flags.get(k) for k in _FLAG_COLS):
            raise BizError("主管不能授予管理或复核身份", 40300, 403)
        return
    raise BizError("无管理权限", 40300, 403)


def _active_super_count_excluding(conn, user_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM users WHERE is_super = 1 AND status = 'active' AND id <> ?",
        (user_id,),
    ).fetchone()
    return int(row["c"])


def _validate_status(status: Any) -> str:
    if status not in ("active", "disabled"):
        raise BizError("账号状态不合法", 40018, 400)
    return str(status)


def create_user(conn, actor_id: Optional[int], payload: Dict[str, Any]) -> Dict[str, Any]:
    if actor_id is None:
        raise BizError("请先登录", 40100, 401)
    actor = dict(_get_user_row(conn, actor_id))
    if not permissions.can_manage_users(actor):
        raise BizError("无管理权限", 40300, 403)
    actor_is_super = permissions.is_super(actor)
    actor_is_admin = permissions.is_admin(actor) and not actor_is_super
    actor_is_supervisor = permissions.is_supervisor(actor) and not actor_is_super and not actor_is_admin

    role = str(payload.get("role") or "reporter")
    if role not in _VALID_ROLES:
        raise BizError("角色不合法", 40001, 400)
    flags = {k: (1 if payload.get(k) else 0) for k in _FLAG_COLS}
    _assert_flag_permission(actor, flags)

    if actor_is_supervisor:
        if role == "admin":
            raise BizError("主管只能创建普通员工账号", 40300, 403)
        role = role if role in ("reporter", "agent") else "reporter"

    if any(flags.values()):
        role = "admin"
    elif role == "admin":
        # 兼容旧口径：role=admin 但未指定具体管理身份时按主管处理
        flags["is_supervisor"] = 1

    dept_raw = str(payload.get("dept") or "").strip()
    if actor_is_supervisor:
        actor_dept = str(actor.get("dept") or "")
        if dept_raw and dept_raw != actor_dept:
            raise BizError("主管只能在本部门创建账号", 40300, 403)
        dept = actor_dept
    else:
        dept = dept_raw

    manager_id = payload.get("manager_id")
    if actor_is_supervisor:
        if manager_id is None:
            manager_id = actor["id"]
    manager_id = _check_manager(conn, actor, None, manager_id)

    username = str(payload.get("username") or "").strip()
    _ensure_unique_username(conn, username)
    password = payload.get("password") or security.random_password()
    status = _validate_status(payload.get("status") or "active")
    name = str(payload.get("name") or "").strip() or "未命名"
    title = str(payload.get("title") or "")
    org = str(payload.get("org") or "")
    cur = conn.execute(
        "INSERT INTO users (name, role, dept, title, username, password_hash, is_super, is_admin, "
        "is_supervisor, is_reviewer, manager_id, org, status, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (name, role, dept, title, username, security.hash_password(str(password)),
         flags["is_super"], flags["is_admin"], flags["is_supervisor"], flags["is_reviewer"],
         manager_id, org, status, now_iso()),
    )
    uid = int(cur.lastrowid)
    record_audit(conn, actor["id"], "user.create", "user", uid, {
        "username": username, "name": name, "role": role, "dept": dept, "title": title,
        "is_super": flags["is_super"], "is_admin": flags["is_admin"],
        "is_supervisor": flags["is_supervisor"], "is_reviewer": flags["is_reviewer"],
        "manager_id": manager_id, "status": status,
    })
    result = _decorate_user(actor, get_user(conn, uid))
    result["initial_password"] = str(password)
    return result


def update_user(conn, actor_id: Optional[int], user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    if actor_id is None:
        raise BizError("请先登录", 40100, 401)
    actor = dict(_get_user_row(conn, actor_id))
    if not permissions.can_manage_users(actor):
        raise BizError("无管理权限", 40300, 403)
    actor_is_super = permissions.is_super(actor)
    actor_is_admin = permissions.is_admin(actor) and not actor_is_super
    actor_is_supervisor = permissions.is_supervisor(actor) and not actor_is_super and not actor_is_admin

    target = dict(_get_user_row(conn, user_id))
    if int(actor_id) == int(user_id):
        raise BizError("不能修改自己的账号", 40300, 403)
    _deny_target(actor, target)

    old_flags = _flag_dict(target)
    new_flags = dict(old_flags)
    requested = False
    for flag in _FLAG_COLS:
        if flag in payload and payload[flag] is not None:
            requested = True
            val = 1 if payload[flag] else 0
            if actor_is_supervisor and val:
                raise BizError("主管不能授予或修改管理/复核身份", 40300, 403)
            if actor_is_admin and flag in ("is_super", "is_admin") and val:
                raise BizError("仅超级管理员可以授予超级管理员或管理员身份", 40300, 403)
            new_flags[flag] = val

    new_role = str(target.get("role") or "reporter")
    if payload.get("role") is not None:
        requested = True
        role_in = str(payload["role"])
        if role_in not in _VALID_ROLES:
            raise BizError("角色不合法", 40001, 400)
        if actor_is_supervisor and role_in == "admin":
            raise BizError("主管不能授予管理员角色", 40300, 403)
        new_role = role_in

    new_dept = str(target.get("dept") or "")
    if payload.get("dept") is not None:
        requested = True
        dept_in = str(payload["dept"]).strip()
        if actor_is_supervisor:
            actor_dept = str(actor.get("dept") or "")
            if dept_in and dept_in != actor_dept:
                raise BizError("主管不能将账号调整到其他部门", 40300, 403)
            new_dept = actor_dept
        else:
            new_dept = dept_in

    new_name = str(target.get("name") or "")
    if payload.get("name") is not None:
        requested = True
        new_name = str(payload["name"])
    new_title = str(target.get("title") or "")
    if payload.get("title") is not None:
        requested = True
        new_title = str(payload["title"])
    new_org = str(target.get("org") or "")
    if payload.get("org") is not None:
        requested = True
        new_org = str(payload["org"])
    new_status = str(target.get("status") or "active")
    if payload.get("status") is not None:
        requested = True
        new_status = _validate_status(payload["status"])
    new_username = str(target.get("username") or "")
    if payload.get("username") is not None:
        requested = True
        new_username = str(payload["username"]).strip()
        _ensure_unique_username(conn, new_username, exclude_id=user_id)

    reset_pw = None
    if payload.get("password"):
        requested = True
        reset_pw = str(payload["password"])

    new_manager_id = target.get("manager_id")
    if "manager_id" in payload:
        requested = True
        mgr_in = payload.get("manager_id")
        if actor_is_supervisor and mgr_in is None:
            mgr_in = actor["id"]
        new_manager_id = _check_manager(conn, actor, user_id, mgr_in)

    if not requested:
        raise BizError("没有需要更新的字段", 40012, 400)

    # 角色与管理身份保持一致：任何管理/复核身份 → role=admin；管理身份全部移除 → 普通账号。
    if any(new_flags.values()):
        new_role = "admin"
    elif new_role == "admin":
        new_role = "reporter"

    # 最后超管保护：任何使启用超管减少到 0 的修改一律拒绝。
    was_active_super = bool(target.get("is_super")) and str(target.get("status") or "") == "active"
    will_be_active_super = bool(new_flags["is_super"]) and new_status == "active"
    if was_active_super and not will_be_active_super:
        if _active_super_count_excluding(conn, user_id) <= 0:
            raise BizError("系统需保留至少一个启用的超级管理员", 40013, 400)

    updates: List[str] = []
    params: List[Any] = []
    changes: Dict[str, Any] = {}

    def _set(col: str, new_val: Any, old_val: Any, label: Optional[str] = None) -> None:
        if new_val != old_val:
            updates.append(f"{col} = ?")
            params.append(new_val)
            changes[label or col] = {"from": old_val, "to": new_val}

    _set("name", new_name, target.get("name"))
    _set("role", new_role, target.get("role"))
    _set("dept", new_dept, target.get("dept"))
    _set("title", new_title, target.get("title"))
    _set("org", new_org, target.get("org"))
    _set("status", new_status, target.get("status"))
    _set("username", new_username, target.get("username"))
    for flag in _FLAG_COLS:
        _set(flag, new_flags[flag], old_flags[flag])
    if "manager_id" in payload:
        _set("manager_id", new_manager_id, target.get("manager_id"))
    if reset_pw is not None:
        updates.append("password_hash = ?")
        params.append(security.hash_password(reset_pw))
        changes["password"] = {"from": None, "to": "***"}

    # 即使请求字段全部与原值相同，也记录一次审计（no-op 修改仍属于账号操作）
    if updates:
        params.append(user_id)
        conn.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?", tuple(params))

    revoked = 0
    if reset_pw is not None or new_status == "disabled":
        cur = conn.execute(
            "UPDATE sessions SET revoked = 1 WHERE user_id = ? AND revoked = 0", (user_id,)
        )
        revoked = int(cur.rowcount or 0)

    detail = {
        "username": new_username, "name": new_name, "fields": sorted(changes.keys()),
        "changes": changes, "sessions_revoked": revoked,
    }
    record_audit(conn, actor["id"], "user.update", "user", user_id, detail)
    result = _decorate_user(actor, get_user(conn, user_id))
    if reset_pw is not None:
        result["initial_password"] = reset_pw
    return result


def delete_user(conn, actor_id: Optional[int], user_id: int) -> Dict[str, Any]:
    if actor_id is None:
        raise BizError("请先登录", 40100, 401)
    actor = dict(_get_user_row(conn, actor_id))
    if not permissions.can_manage_users(actor):
        raise BizError("无管理权限", 40300, 403)
    target = dict(_get_user_row(conn, user_id))
    if int(actor_id) == int(user_id):
        raise BizError("不能删除自己的账号", 40300, 403)
    _deny_target(actor, target)
    if bool(target.get("is_super")) and str(target.get("status") or "") == "active":
        if _active_super_count_excluding(conn, user_id) <= 0:
            raise BizError("系统需保留至少一个启用的超级管理员", 40013, 400)
    refs = conn.execute(
        "SELECT COUNT(*) AS c FROM hazards WHERE reporter_id = ? OR assignee_id = ?",
        (user_id, user_id),
    ).fetchone()["c"]
    acc_refs = conn.execute(
        "SELECT COUNT(*) AS c FROM accountability_records WHERE target_user_id = ?",
        (user_id,),
    ).fetchone()["c"]
    if int(refs) > 0 or int(acc_refs) > 0:
        raise BizError("该账号存在关联事件，请改为停用而非删除", 40014, 400)
    conn.execute("DELETE FROM notifications WHERE user_id = ?", (user_id,))
    conn.execute("UPDATE users SET manager_id = NULL WHERE manager_id = ? AND id <> ?", (user_id, user_id))
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    record_audit(conn, actor["id"], "user.delete", "user", user_id, {
        "username": target.get("username"), "name": target.get("name"),
        "role": target.get("role"), "dept": target.get("dept"),
    }, actor_name=actor.get("name", ""), actor_dept=str(actor.get("dept") or ""))
    return {"id": user_id, "deleted": True, "username": target.get("username")}


# ---------------------------------------------------------------------------
# 配置：阈值 & 模型提供方
# ---------------------------------------------------------------------------
def _get_cfg(conn, key: str) -> Optional[str]:
    row = conn.execute("SELECT value FROM app_config WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _set_cfg(conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_config (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, now_iso()),
    )


def get_thresholds(conn) -> Dict[str, Any]:
    raw = _get_cfg(conn, "thresholds")
    merged = dict(DEFAULT_THRESHOLDS)
    if raw:
        try:
            merged.update(json.loads(raw))
        except Exception:
            pass
    return merged


def set_thresholds(conn, actor_id: Optional[int], values: Dict[str, Any]) -> Dict[str, Any]:
    current = get_thresholds(conn)
    for k, v in (values or {}).items():
        if k in DEFAULT_THRESHOLDS:
            current[k] = v
    _set_cfg(conn, "thresholds", json.dumps(current, ensure_ascii=False))
    record_audit(conn, actor_id, "config.thresholds.update", "config", None,
                 {"keys": list((values or {}).keys())})
    return current


def get_providers(conn) -> Dict[str, Any]:
    providers, stored_active = llm_provider.load_raw_config(conn)
    providers = llm_provider.ensure_builtin_provider(providers)
    # active 只能指向存在且可用的启用 LLM 或内置规则引擎；历史脏值按内置规则回显
    active = llm_provider.normalize_active_id(providers, stored_active)
    # 隐藏 api_key 明文，仅返回是否已配置
    safe = []
    for p in providers:
        q = dict(p)
        q["has_key"] = bool(q.get("api_key"))
        q.pop("api_key", None)
        safe.append(q)
    return {"providers": safe, "active": active}


def set_providers(conn, actor_id: Optional[int], providers: List[Dict[str, Any]],
                  active: Optional[str] = None) -> Dict[str, Any]:
    # 读取现有提供方，按 id 保留已存密钥（前端回传时通常不含 api_key 明文）
    existing, existing_active = llm_provider.load_raw_config(conn)
    existing_keys: Dict[str, str] = {}
    for e in existing:
        if e.get("id") and e.get("api_key"):
            existing_keys[str(e["id"])] = str(e["api_key"])
    cleaned: List[Dict[str, Any]] = []
    used_ids: set = set()
    for item in providers or []:
        if not isinstance(item, dict):
            raise BizError("模型提供方配置格式不正确", 40098, 400)
        q = dict(item)
        is_builtin = bool(q.get("is_builtin"))
        q["is_builtin"] = is_builtin
        pid = str(q.get("id") or "").strip()
        if not pid:
            if is_builtin:
                pid = str(llm_provider.BUILTIN_PROVIDER["id"])
            else:
                pid = llm_provider.new_provider_id(used_ids | set(existing_keys))
        if pid in used_ids:
            raise BizError("模型提供方 id 不能重复", 40098, 400)
        q["id"] = pid
        used_ids.add(pid)

        kind = str(q.get("kind") or "llm")
        if is_builtin:
            kind = "rule"
        if kind not in ("rule", "llm"):
            raise BizError("模型提供方类型不合法", 40098, 400)
        q["kind"] = kind

        base = q.get("base_url") or ""
        q["base_url"] = llm_provider.validate_base_url(base) if str(base).strip() else ""
        q["model"] = str(q.get("model") or "").strip()
        if not isinstance(q.get("name"), str):
            q["name"] = str(q.get("name") or "")
        q["enabled"] = bool(q.get("enabled", True))

        if is_builtin:
            q["api_key"] = ""
        else:
            key = str(q.get("api_key") or "").strip()
            if not key and pid in existing_keys:
                key = existing_keys[pid]
            q["api_key"] = key
        cleaned.append(q)
    if not any(p.get("is_builtin") for p in cleaned):
        builtin = dict(llm_provider.BUILTIN_PROVIDER)
        if builtin["id"] in used_ids:
            builtin["id"] = llm_provider.new_provider_id(used_ids)
        cleaned.insert(0, builtin)

    # active 缺失时保留原 active；非法/禁用/不存在一律回退内置规则引擎
    requested_active = str(active or "").strip() or str(existing_active or "").strip()
    effective_active = llm_provider.normalize_active_id(cleaned, requested_active)
    _set_cfg(conn, "ai_providers", json.dumps(cleaned, ensure_ascii=False))
    _set_cfg(conn, "ai_active_provider", effective_active)
    record_audit(conn, actor_id, "config.providers.update", "config", None,
                 {"count": len(cleaned), "active": effective_active,
                  "requested_active": requested_active or None})
    return get_providers(conn)


def list_provider_models(conn, provider_id: Optional[str] = None,
                         base_url: Optional[str] = None,
                         api_key: Optional[str] = None) -> Dict[str, Any]:
    """获取上游模型列表（超管配置用）；可传已存 provider_id 或临时 base_url/api_key。"""
    return llm_provider.list_provider_models(
        conn, provider_id=provider_id, base_url=base_url, api_key=api_key,
    )


# ---------------------------------------------------------------------------
# AI 疑问复核
# ---------------------------------------------------------------------------
def create_review_request(conn, hazard_id: int, requester_id: int, reason: str) -> Dict[str, Any]:
    # 与工单撤回共用写锁：先取锁再复查状态，避免“撤单”与“新建待审复核”交叉后留下孤立审核。
    begin_immediate(conn)
    row = conn.execute("SELECT id, title, status FROM hazards WHERE id = ?", (hazard_id,)).fetchone()
    if row is None:
        raise BizError("事件不存在", 40402, 404)
    if row["status"] == "withdrawn":
        raise BizError("该事件已撤回，不能发起复核申请", 40912, 409)
    requester = conn.execute(
        "SELECT id, name, is_super, is_supervisor, is_reviewer FROM users WHERE id = ?",
        (requester_id,),
    ).fetchone()
    if requester is None:
        raise BizError("用户不存在", 40401, 404)
    # 纯复核员不可发起复核请求（口径见 services/permissions.py）
    from . import permissions
    if not permissions.can_request_review(dict(requester)):
        raise BizError("纯复核员不能发起复核请求", 40300, 403)
    name = requester["name"]
    cur = conn.execute(
        "INSERT INTO reviews (hazard_id, requested_by, requester_name, reason, status, created_at) "
        "VALUES (?, ?, ?, ?, 'pending', ?)",
        (hazard_id, requester_id, name, reason or "", now_iso()),
    )
    rid = int(cur.lastrowid)
    record_audit(conn, requester_id, "review.request", "hazard", hazard_id,
                 {"review_id": rid, "reason": reason})
    return _review_dict(conn, rid)


def _review_payload(conn, row) -> Dict[str, Any]:
    """复核单对外结构：reviews 原列 + 关联工单摘要（管理队列 / 本人申请 / 撤回返回一致）。"""
    d = dict(row)
    hz = conn.execute(
        "SELECT code, title, status, reporter_id FROM hazards WHERE id = ?",
        (d["hazard_id"],),
    ).fetchone()
    if hz is not None:
        d["hazard_code"] = hz["code"]
        d["hazard_title"] = hz["title"]
        d["hazard_status"] = hz["status"]
        d["hazard_reporter_id"] = hz["reporter_id"]
    else:
        d["hazard_code"] = ""
        d["hazard_title"] = ""
        d["hazard_status"] = ""
        d["hazard_reporter_id"] = None
    return d


def _review_row(conn, review_id: int):
    row = conn.execute("SELECT * FROM reviews WHERE id = ?", (review_id,)).fetchone()
    if row is None:
        raise BizError("复核记录不存在", 40404, 404)
    return row


def _review_dict(conn, review_id: int) -> Dict[str, Any]:
    return _review_payload(conn, _review_row(conn, review_id))


def _list_reviews_where(conn, where: str, params: tuple) -> List[Dict[str, Any]]:
    rows = conn.execute(
        f"SELECT * FROM reviews WHERE {where} ORDER BY id DESC", params
    ).fetchall()
    return [_review_payload(conn, r) for r in rows]


def list_reviews(conn, status: Optional[str] = None) -> List[Dict[str, Any]]:
    """管理复核队列（动态归属见 permissions.can_review_decide）。"""
    if status:
        return _list_reviews_where(conn, "status = ?", (status,))
    return _list_reviews_where(conn, "1 = 1", ())


def list_my_reviews(conn, requester_id: int, status: Optional[str] = None) -> List[Dict[str, Any]]:
    """本人发起的复核申请（仅 requested_by=当前用户；结构与管理队列一致，不暴露他人）。"""
    if status:
        return _list_reviews_where(conn, "requested_by = ? AND status = ?", (requester_id, status))
    return _list_reviews_where(conn, "requested_by = ?", (requester_id,))


def withdraw_review(conn, review_id: int, actor_id: int) -> Dict[str, Any]:
    """申请人本人撤回自己「待审」的复核申请：pending -> withdrawn（保留记录供审计）。

    - 仅申请人本人（requested_by）可撤回，其他登录用户 403（不返回他人记录内容）；
    - 仅 pending 可撤回；已通过 / 已驳回 / 已撤回均 409；
    - 写事务 + 条件更新，防并发重复撤回 / 撤回与决策竞争；
    - 不写时间轴、不改工单状态；写 review.withdraw 审计。
    """
    begin_immediate(conn)
    rec = _review_row(conn, review_id)
    if int(rec["requested_by"] or 0) != int(actor_id or 0):
        raise BizError("只有申请人本人可以撤回复核申请", REVIEW_WITHDRAW_FORBIDDEN_CODE, 403)
    if rec["status"] != "pending":
        raise BizError("该复核已处理，不可撤回", REVIEW_WITHDRAW_CONFLICT_CODE, 409)
    cur = conn.execute(
        "UPDATE reviews SET status = 'withdrawn' WHERE id = ? AND requested_by = ? AND status = 'pending'",
        (review_id, actor_id),
    )
    if cur.rowcount != 1:
        raise BizError("该复核已处理，不可撤回", REVIEW_WITHDRAW_CONFLICT_CODE, 409)
    record_audit(conn, actor_id, "review.withdraw", "hazard", rec["hazard_id"],
                 {"review_id": review_id, "hazard_id": rec["hazard_id"], "status": "withdrawn"})
    return _review_dict(conn, review_id)


def withdraw_pending_reviews_for_hazard(conn, hazard_id: int,
                                        operator_id: Optional[int] = None) -> int:
    """工单级联：工单被上报人撤回时，取消该工单上所有待审复核（pending -> withdrawn）。

    供 hazards 撤回链路在同一写事务内调用（本函数不自行开启事务，也不改工单状态）；
    保留复核记录并逐条写 review.withdraw 审计。返回取消条数。
    """
    rows = conn.execute(
        "SELECT id FROM reviews WHERE hazard_id = ? AND status = 'pending' ORDER BY id",
        (hazard_id,),
    ).fetchall()
    cancelled = 0
    for r in rows:
        cur = conn.execute(
            "UPDATE reviews SET status = 'withdrawn' WHERE id = ? AND status = 'pending'",
            (int(r["id"]),),
        )
        if cur.rowcount != 1:
            continue
        cancelled += 1
        record_audit(conn, operator_id, "review.withdraw", "hazard", hazard_id,
                     {"review_id": int(r["id"]), "hazard_id": hazard_id,
                      "status": "withdrawn", "auto": True, "reason": "工单已撤回"})
    return cancelled


def decide_review(conn, review_id: int, decider_id: int, approve: bool, note: str) -> Dict[str, Any]:
    begin_immediate(conn)
    rec = _review_row(conn, review_id)
    if rec["status"] != "pending":
        raise BizError("该复核已处理", 40020, 400)
    decider = conn.execute(
        "SELECT id, name, is_super, is_supervisor, is_reviewer, status FROM users WHERE id = ?",
        (decider_id,),
    ).fetchone()
    if decider is None:
        raise BizError("复核人不存在", 40401, 404)
    # 动态复核归属（口径见 services/permissions.py）：
    # 存在启用复核员（is_reviewer=1 且 status='active'）→ 仅复核员可处理；
    # 不存在启用复核员 → 主管可处理；超管始终兜底。纯复核员 / 处置人不可处理。
    from . import permissions
    if not permissions.can_review_decide(conn, dict(decider)):
        raise BizError("无复核权限", permissions.REVIEW_FORBIDDEN_CODE, 403)
    # 自审回避：本人发起或本人上报工单的复核，任何审批人（含超管）都不能处理。
    if int(rec["requested_by"] or 0) == int(decider_id or 0):
        raise BizError("不能处理本人提交的复核申请", REVIEW_SELF_FORBIDDEN_CODE, 403)
    hz = conn.execute(
        "SELECT reporter_id FROM hazards WHERE id = ?", (rec["hazard_id"],)
    ).fetchone()
    if hz is not None and int(hz["reporter_id"] or 0) == int(decider_id or 0):
        raise BizError("不能处理本人上报工单的复核申请", REVIEW_SELF_FORBIDDEN_CODE, 403)
    status = "approved" if approve else "rejected"
    cur = conn.execute(
        "UPDATE reviews SET status = ?, decided_by = ?, decider_name = ?, decision_note = ?, decided_at = ? "
        "WHERE id = ? AND status = 'pending'",
        (status, decider_id, decider["name"], note or "", now_iso(), review_id),
    )
    if cur.rowcount != 1:
        raise BizError("该复核已处理", 40020, 400)
    record_audit(conn, decider_id, "review.decide", "hazard", rec["hazard_id"],
                 {"review_id": review_id, "status": status, "note": note})
    return _review_dict(conn, review_id)
