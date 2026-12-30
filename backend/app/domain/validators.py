"""业务校验常量（与客户端 domain/validation.ets 对齐）。"""
from __future__ import annotations

from .. import config

MAX_IMAGES = config.MAX_IMAGES
MAX_DESC_LEN = config.REPORT_MAX_LEN
MAX_LOCATION_LEN = 100
MAX_NOTE_LEN = config.NOTE_MAX_LEN
MAX_DEPARTMENT_LEN = 50

__all__ = ["MAX_IMAGES", "MAX_DESC_LEN", "MAX_LOCATION_LEN", "MAX_NOTE_LEN", "MAX_DEPARTMENT_LEN"]
