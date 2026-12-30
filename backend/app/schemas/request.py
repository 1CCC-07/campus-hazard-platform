"""请求体契约。"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class AcceptRequest(BaseModel):
    operator_id: int


class ReviewRequest(BaseModel):
    operator_id: int
    decision: Literal["pass", "reject"]
    remark: str = Field(default="", max_length=200)


class CommentRequest(BaseModel):
    actor_id: int
    content: str = Field(min_length=1, max_length=200)


class DispatchRequest(BaseModel):
    operator_id: int
    assignee_id: int
    department: str = Field(default="", max_length=50)
    deadline_hours: int = Field(default=24, ge=1, le=720)
    remark: str = Field(default="", max_length=200)


# ---- 账号与密码登录（新增） ----
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=100)


class CreateUserRequest(BaseModel):
    name: str = Field(default="", max_length=50)
    role: Literal["reporter", "agent", "admin"] = "reporter"
    dept: str = Field(default="", max_length=50)
    title: str = Field(default="", max_length=50)
    username: str = Field(min_length=1, max_length=50)
    password: Optional[str] = Field(default=None, max_length=100)
    is_super: bool = False
    is_admin: bool = False
    is_supervisor: bool = False
    is_reviewer: bool = False
    manager_id: Optional[int] = None
    org: str = Field(default="", max_length=50)


class UpdateUserRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=50)
    role: Optional[Literal["reporter", "agent", "admin"]] = None
    dept: Optional[str] = Field(default=None, max_length=50)
    title: Optional[str] = Field(default=None, max_length=50)
    username: Optional[str] = Field(default=None, max_length=50)
    password: Optional[str] = Field(default=None, max_length=100)
    is_super: Optional[bool] = None
    is_admin: Optional[bool] = None
    is_supervisor: Optional[bool] = None
    is_reviewer: Optional[bool] = None
    manager_id: Optional[int] = None
    org: Optional[str] = Field(default=None, max_length=50)
    status: Optional[Literal["active", "disabled"]] = None


class ThresholdsRequest(BaseModel):
    values: Dict[str, Any] = Field(default_factory=dict)


class ProviderItem(BaseModel):
    id: Optional[str] = None
    name: str = Field(default="", max_length=60)
    kind: Literal["rule", "llm"] = "llm"
    base_url: str = Field(default="", max_length=200)
    model: str = Field(default="", max_length=80)
    api_key: Optional[str] = Field(default="", max_length=200)
    enabled: bool = True
    is_builtin: bool = False


class ProvidersRequest(BaseModel):
    providers: List[ProviderItem] = Field(default_factory=list)
    active: Optional[str] = None


class ProviderModelsRequest(BaseModel):
    """获取模型列表：可用已保存的 provider_id，或临时输入 base_url + api_key（不落库）。"""
    provider_id: Optional[str] = Field(default=None, max_length=100)
    base_url: Optional[str] = Field(default=None, max_length=300)
    api_key: Optional[str] = Field(default=None, max_length=500)


class ReviewRequestBody(BaseModel):
    requester_id: int
    reason: str = Field(default="", max_length=200)


class ReviewDecisionBody(BaseModel):
    decider_id: int
    approve: bool
    note: str = Field(default="", max_length=200)


# ---- 退回 / 撤回 / 重提 / 指引（新增，仅新增不改既有） ----
class ReturnRequest(BaseModel):
    operator_id: int
    reason: str = Field(default="", max_length=200)


class WithdrawRequest(BaseModel):
    operator_id: int


class ResubmitRequest(BaseModel):
    """重提补充信息（multipart 场景下以 Form 传参，此模型供 JSON/校验参考）。"""
    reporter_id: int
    description: Optional[str] = Field(default=None, max_length=200)
    building_id: Optional[int] = None
    location_detail: Optional[str] = Field(default=None, max_length=100)


class GuidanceRequest(BaseModel):
    operation: Literal["rectify", "report"] = "rectify"
    use_model: bool = False


# ---- 事件优先级 / 督办 / 问责（新增，仅新增不改既有） ----
class PriorityRequest(BaseModel):
    operator_id: int
    priority: Literal["urgent", "high", "normal", "low"]
    remark: str = Field(default="", max_length=200)


class SuperviseRequest(BaseModel):
    operator_id: int
    target_user_id: int
    note: str = Field(default="", max_length=200)
    request_accountability: bool = False
    accountability_reason: str = Field(default="", max_length=200)


class AccountabilityDecisionRequest(BaseModel):
    operator_id: int
    approve: bool
    note: str = Field(default="", max_length=200)


# ---- 审计策略 / 维护（仅超管） ----
class AuditMaintenanceRequest(BaseModel):
    """维护动作：archive=归档，cleanup=清理；均默认 true（立即归档+清理）。"""
    archive: bool = True
    cleanup: bool = True
