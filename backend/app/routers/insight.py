"""潜在危险预警路由：基于既有事件数据的规则预警（任意登录用户可查询）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import config, database
from ..core.errors import ok
from ..services.risk_forecast import compute_alerts, push_alerts
from .deps import AuthContext, require_auth

router = APIRouter(tags=["智能预警"])


@router.get(f"{config.API_PREFIX}/risk-alerts", summary="潜在危险预警：超期/迫近/高危未闭环/复发/趋势")
def api_risk_alerts(auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(compute_alerts(conn))


@router.post(f"{config.API_PREFIX}/risk-alerts/notify", summary="将高风险/中风险预警推送到主管消息中心")
def api_risk_alerts_notify(auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(push_alerts(conn, auth.user_id))
