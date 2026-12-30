"""数据库兼容层：统一从 app.database 暴露，保持事务与连接语义不变。"""
from __future__ import annotations

from ..database import (  # noqa: F401
    SCHEMA, begin_immediate, connect, get_conn, init_db, iso, now, now_iso, parse_iso, plus_hours,
    reset_db, row_to_dict, rows_to_dicts,
)
