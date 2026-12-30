"""认证服务：登录签发会话令牌、令牌校验、登出吊销、当前用户查询。

安全要点：
- 令牌使用标准库 secrets 生成高熵随机值，仅在登录响应下发一次；
- 数据库 sessions 表只保存令牌的 SHA-256 哈希，不保存明文令牌；
- 校验时检查会话是否存在、未吊销、未过期且用户为 active；
- 允许同一用户多会话并存，登出仅吊销当前令牌。
"""
from __future__ import annotations

from typing import Any, Dict

from .. import config
from ..core import security
from ..core.errors import BizError
from ..database import iso, now, parse_iso, plus_hours
from . import admin_service, audit_service, permissions


def _public_user(conn=None, row: Any = None) -> Dict[str, Any]:
    """对外用户对象：剔除 password_hash，并附带 permissions 能力字段（供三端隐藏越权内容）。"""
    user = dict(row)
    user.pop("password_hash", None)
    if conn is not None:
        user["permissions"] = permissions.permissions_for(conn, user)
    return user


def login(conn, username: str, password: str) -> Dict[str, Any]:
    """校验账号密码并签发会话；失败由 admin_service.authenticate 抛 40110。"""
    user = admin_service.authenticate(conn, username.strip(), password)
    token = security.generate_session_token()
    token_hash = security.hash_token(token)
    created = now()
    expires = plus_hours(created, config.SESSION_TTL_HOURS)
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at, revoked) "
        "VALUES (?, ?, ?, ?, 0)",
        (token_hash, int(user["id"]), iso(created), iso(expires)),
    )
    return {"token": token, "expires_at": iso(expires), "user": _public_user(conn, user)}


def validate_token(conn, token: str) -> Dict[str, Any]:
    """根据明文令牌返回当前用户；缺失/伪造/过期/吊销/用户停用均抛 401。"""
    if token is None or token.strip() == "":
        raise BizError("请先登录", 40100, 401)
    token_hash = security.hash_token(token.strip())
    row = conn.execute(
        "SELECT s.id AS session_id, s.expires_at AS session_expires_at, s.revoked, u.* "
        "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
        (token_hash,),
    ).fetchone()
    if row is None or int(row["revoked"]) != 0 or row["status"] != "active":
        raise BizError("登录已失效，请重新登录", 40111, 401)
    try:
        expires_at = parse_iso(str(row["session_expires_at"]))
    except Exception:  # noqa: BLE001 - 损坏的过期时间按失效处理
        raise BizError("登录已失效，请重新登录", 40111, 401)
    if expires_at <= now():
        raise BizError("登录已失效，请重新登录", 40111, 401)
    return _public_user(conn, row)


def logout(conn, token_hash: str, actor_id: int | None = None, actor_name: str = "",
           actor_dept: str | None = None) -> None:
    """吊销当前会话令牌（仅当前令牌，其他会话不受影响）并记录退出审计。"""
    conn.execute("UPDATE sessions SET revoked = 1 WHERE token_hash = ? AND revoked = 0", (token_hash,))
    if actor_id is not None:
        row = conn.execute("SELECT username FROM users WHERE id = ?", (actor_id,)).fetchone()
        audit_service.record_audit(
            conn, actor_id, "logout", "user", actor_id,
            {"username": row["username"] if row is not None else ""},
            actor_name=actor_name, actor_dept=actor_dept,
        )


def me(conn, user_id: int) -> Dict[str, Any]:
    """返回当前有效用户信息（不含密码哈希）。"""
    row = conn.execute(
        "SELECT * FROM users WHERE id = ? AND status = 'active'", (user_id,)
    ).fetchone()
    if row is None:
        raise BizError("登录已失效，请重新登录", 40111, 401)
    return _public_user(conn, row)
