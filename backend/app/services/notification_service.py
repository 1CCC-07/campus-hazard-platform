"""通知服务，保留原有单条消息接口。"""
from __future__ import annotations

from .. import database
from ..repositories import notifications
from .impl import add_notification, list_notifications, read_notification  # noqa: F401


def read_hazard_notifications(conn, hazard_id: int, user_id: int) -> int:
    """按打开的事件标记当前用户的未读消息，不影响后续新消息。"""
    database.begin_immediate(conn)
    marked = notifications.mark_hazard_read(conn, hazard_id, user_id)
    from .admin_service import record_audit
    record_audit(conn, user_id, "notification.hazard_read", "hazard", hazard_id,
                 {"hazard_id": hazard_id, "marked": marked})
    return marked
