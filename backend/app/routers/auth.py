"""认证路由：账号 + 密码登录、登出吊销当前令牌、当前用户查询。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import config, database
from ..core.errors import ok
from ..schemas import ApiResponse, LoginData, User
from ..schemas.request import LoginRequest
from ..services import auth_service
from .deps import AuthContext, require_auth

router = APIRouter(tags=["认证"])


@router.post(f"{config.API_PREFIX}/auth/login", response_model=ApiResponse[LoginData],
             summary="账号密码登录（成功返回 token / expires_at / user）")
def api_login(body: LoginRequest):
    with database.get_conn() as conn:
        data = auth_service.login(conn, body.username.strip(), body.password)
        return ok(data)


@router.post(f"{config.API_PREFIX}/auth/logout", response_model=ApiResponse[None],
             summary="退出登录（吊销当前会话令牌）")
def api_logout(auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        auth_service.logout(conn, auth.token_hash, auth.user_id, auth.user.get("name", ""),
                            auth.user.get("dept", ""))
        return ok(None)


@router.get(f"{config.API_PREFIX}/auth/me", response_model=ApiResponse[User],
            summary="当前登录用户（用于客户端校验会话有效性）")
def api_me(auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(auth_service.me(conn, auth.user_id))
