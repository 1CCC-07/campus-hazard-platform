"""楼栋数据访问（薄封装 app.services.impl 中既有 SQL 语义）。"""
from __future__ import annotations

from ..services.impl import _get_building as get_building  # noqa: F401
