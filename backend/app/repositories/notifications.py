"""通知数据访问，兼容既有接口。"""
from __future__ import annotations

from ..services.impl import (  # noqa: F401
    add_notification as add_notification, list_notifications as list_notifications,
    read_notification as read_notification,
)


def mark_hazard_read(conn, hazard_id: int, user_id: int) -> int:
    """仅匹配该事件和直接合并到它的子事件，不反向扩展到父事件。"""
    cursor = conn.execute(
        """UPDATE notifications SET is_read = 1
           WHERE user_id = ? AND is_read = 0
             AND EXISTS (
                 SELECT 1 FROM hazards h
                 WHERE h.id = notifications.hazard_id
                   AND (h.id = ? OR h.merged_into_id = ?)
             )""",
        (user_id, hazard_id, hazard_id),
    )
    return cursor.rowcount
