"""认证契约：登录结果（令牌、过期时间与用户信息）。"""
from __future__ import annotations

from pydantic import BaseModel

from .hazard import User


class LoginData(BaseModel):
    """登录成功返回：明文令牌仅在登录响应下发一次；user 不含 password_hash。"""
    token: str
    expires_at: str
    user: User
