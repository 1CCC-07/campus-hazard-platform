"""三端统一 AI 助手契约模型（问答 + 受限写操作，三端扁平字段一致）。

说明：本模块仅定义请求/响应模型，不新增/修改数据库表；会话历史不落库。
鉴权沿用既有 Bearer 令牌 + ensure_actor 一致性校验（请求体 user_id 须与令牌用户一致）。
"""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from .hazard import Hazard


class AssistantMessage(BaseModel):
    """单条会话消息（仅客户端当前会话内存中使用，不落库）。"""
    role: Literal["user", "assistant"]
    text: str = Field(default="", max_length=2000)


class AssistantAction(BaseModel):
    """助手动作提议（扁平字段，便于跨端严格类型；未确认不得执行）。"""
    type: Literal["create_report", "dispatch"]
    summary: str = ""
    hazard_id: int = 0
    hazard_code: str = ""
    assignee_id: int = 0
    assignee_name: str = ""
    department: str = ""
    deadline_hours: int = 0
    remark: str = ""
    description: str = ""
    building_id: int = 0
    building_name: str = ""
    location_detail: str = ""


class AssistantChatRequest(BaseModel):
    user_id: int
    message: str = Field(default="", max_length=500)
    history: List[AssistantMessage] = Field(default_factory=list)


class AssistantChatData(BaseModel):
    reply: str
    model_used: Literal["llm", "rule"] = "rule"
    degraded: bool = True
    action: Optional[AssistantAction] = None


class AssistantExecuteRequest(BaseModel):
    user_id: int
    type: Literal["create_report", "dispatch"]
    request_id: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    building_id: int = 0
    location_detail: str = Field(default="", max_length=500)
    hazard_id: int = 0
    assignee_id: int = 0
    department: str = Field(default="", max_length=100)
    deadline_hours: int = 24
    remark: str = Field(default="", max_length=500)


class AssistantExecuteData(BaseModel):
    type: str
    message: str
    hazard: Optional[Hazard] = None
