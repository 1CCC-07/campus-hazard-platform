"""消息路由：要求 Bearer 令牌，仅可查看/操作本人消息。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from .. import config, database, services
from ..core.errors import ok
from ..schemas import ApiResponse, NotificationItem
from ..services import notification_service
from .deps import AuthContext, require_auth

router = APIRouter(tags=["消息"])


@router.get(f"{config.API_PREFIX}/notifications", response_model=ApiResponse[list[NotificationItem]], summary="我的消息列表")
def api_notifications(user_id: Optional[int] = Query(default=None),
                      auth: AuthContext = Depends(require_auth)):
    target_id: int = auth.user_id if user_id is None else user_id
    with database.get_conn() as conn:
        return ok(services.list_notifications(conn, target_id, auth.user_id))


@router.post(f"{config.API_PREFIX}/notifications/{{notification_id}}/read", response_model=ApiResponse[None],
             summary="标记消息已读")
def api_notification_read(notification_id: int, auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        services.read_notification(conn, notification_id, auth.user_id)
        return ok(None)


@router.post(f"{config.API_PREFIX}/notifications/hazard/{{hazard_id}}/read", response_model=ApiResponse[int],
             summary="标记本人在该事件及其合并子事件下的消息已读，返回本次变更条数")
def api_hazard_notifications_read(hazard_id: int, auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(notification_service.read_hazard_notifications(conn, hazard_id, auth.user_id))
