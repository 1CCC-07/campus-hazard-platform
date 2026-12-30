"""隐患上报与查询服务（兼容再导出）。"""
from __future__ import annotations

from .impl import (  # noqa: F401
    accept_hazard, comment_hazard, create_hazard, dispatch_hazard, get_hazard_detail, guidance_for,
    list_buildings, list_hazards, list_users, resubmit_hazard, return_hazard, serialize_hazard,
    withdraw_hazard, _merge_into_existing, find_duplicate, pick_assignee,
)
