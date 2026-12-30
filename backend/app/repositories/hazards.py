"""隐患数据访问（薄封装 app.services.impl 中既有 SQL 语义）。"""
from __future__ import annotations

from ..services.impl import (  # noqa: F401
    _finalize_code as finalize_code, _get_hazard_row as get_hazard_row,
    serialize_hazard as serialize_hazard,
)
