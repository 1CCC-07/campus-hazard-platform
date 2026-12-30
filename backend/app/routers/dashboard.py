"""管理看板统计路由（需令牌）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import config, database
from ..core.errors import ok
from ..services.stats_service import dashboard_overview
from .deps import AuthContext, require_auth

router = APIRouter(tags=["管理看板"])


@router.get(f"{config.API_PREFIX}/dashboard/overview", summary="看板总览：KPI / 趋势 / 分布 / 楼栋 / 人员")
def api_dashboard_overview(auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(dashboard_overview(conn))
