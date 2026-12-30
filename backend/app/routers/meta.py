"""元数据路由：字典（只增不改）。"""
from __future__ import annotations

from fastapi import APIRouter

from .. import config
from ..core.errors import ok
from ..services.dict_service import dictionaries

router = APIRouter(tags=["元数据"])


@router.get(f"{config.API_PREFIX}/meta/dictionaries", summary="业务字典（类别/等级/状态/动作/通知类型）")
def api_dictionaries():
    return ok(dictionaries())
