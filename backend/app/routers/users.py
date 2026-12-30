"""基础数据路由：用户（需令牌）、健康检查（公开）。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from .. import config, database, services
from ..core.errors import ok
from ..schemas import ApiResponse, User
from ..services import llm_provider
from .deps import AuthContext, require_auth

router = APIRouter(tags=["基础数据"])


@router.get(f"{config.API_PREFIX}/users", response_model=ApiResponse[list[User]], summary="用户列表（可按角色筛选）")
def api_users(role: Optional[str] = Query(default=None, description="reporter / agent / admin"),
              auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(services.list_users(conn, role))


@router.get(f"{config.API_PREFIX}/health", summary="健康检查（公开）")
def api_health():
    with database.get_conn() as conn:
        conn.execute("SELECT 1").fetchone()
        ai_enabled = llm_provider.resolve_active_provider(conn) is not None
    return ok({"status": "up", "ai_enabled": ai_enabled})
