"""路由公共依赖：Bearer 会话令牌解析、当前用户校验、操作人一致性校验、上传读取、响应信封。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from fastapi import Header, UploadFile

from .. import config, database
from ..core import audit_context
from ..core import security
from ..core.errors import BizError, ok
from ..services import auth_service

__all__ = ["ok", "AuthContext", "require_auth", "ensure_actor", "read_uploads"]


class AuthContext:
    """一次已认证请求的上下文：令牌用户为唯一可信操作人。"""

    def __init__(self, user: Dict[str, Any], token: str, token_hash: str):
        self.user = user
        self.token = token
        self.token_hash = token_hash

    @property
    def user_id(self) -> int:
        return int(self.user["id"])


def _parse_bearer(authorization: Optional[str]) -> str:
    if authorization is None or str(authorization).strip() == "":
        raise BizError("请先登录", 40100, 401)
    parts = str(authorization).strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or parts[1].strip() == "":
        raise BizError("请先登录", 40100, 401)
    return parts[1].strip()


def require_auth(authorization: Optional[str] = Header(default=None, alias="Authorization")) -> AuthContext:
    """解析 Authorization: Bearer <token> 并校验会话；缺失/非法/过期/吊销一律 401。"""
    token = _parse_bearer(authorization)
    token_hash = security.hash_token(token)
    with database.get_conn() as conn:
        user = auth_service.validate_token(conn, token)
    audit_context.set_actor(user)
    return AuthContext(user=user, token=token, token_hash=token_hash)


def ensure_actor(auth: AuthContext, actor_id: int) -> None:
    """请求体/表单中的操作人标识必须与令牌用户一致，否则 40307。"""
    if actor_id is None or int(actor_id) != auth.user_id:
        raise BizError("身份与登录用户不一致", 40307, 403)


def read_uploads(files: List[UploadFile]) -> List[tuple]:
    """读取上传文件，单文件最多读取 MAX_IMAGE_BYTES+1 字节，避免超大文件占满内存。"""
    result: List[Tuple[str, str, bytes]] = []
    for f in files:
        data = f.file.read(config.MAX_IMAGE_BYTES + 1)
        result.append((f.filename or "image.jpg", f.content_type or "application/octet-stream", data))
    return result
