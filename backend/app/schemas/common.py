"""通用契约：类型别名、响应信封、分页。"""
from __future__ import annotations

from typing import Generic, Literal, Optional, TypeVar

from pydantic import BaseModel

T = TypeVar("T")

Role = Literal["reporter", "agent", "admin"]
HazardStatus = Literal[
    "pending", "dispatched", "processing", "reviewing", "closed", "merged", "returned", "withdrawn"
]
Severity = Literal["high", "medium", "low"]
Priority = Literal["urgent", "high", "normal", "low"]
Category = Literal["fire", "electric", "facility", "environment", "lab", "traffic", "other"]
AiMode = Literal["llm", "fallback", "manual"]
ImageKind = Literal["before", "after"]


class ApiResponse(BaseModel, Generic[T]):
    code: int = 0
    message: str = "ok"
    data: Optional[T] = None


class PageResult(BaseModel, Generic[T]):
    list: list[T]
    total: int
