"""楼栋路由（需令牌）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import config, database, services
from ..core.errors import ok
from ..schemas import ApiResponse, Building
from .deps import AuthContext, require_auth

router = APIRouter(tags=["基础数据"])


@router.get(f"{config.API_PREFIX}/buildings", response_model=ApiResponse[list[Building]], summary="楼栋列表")
def api_buildings(auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(services.list_buildings(conn))
