"""AI 决策结果契约（只新增可选字段，不改既有字段）。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel

from .hazard import AiResult, Hazard


class DispatchInfo(BaseModel):
    rule_matched: str
    auto: bool


class CreateHazardData(BaseModel):
    hazard: Hazard
    ai_result: AiResult
    dispatch: DispatchInfo
    duplicate_of: Optional[int] = None
