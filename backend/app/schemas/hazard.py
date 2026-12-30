"""基础数据与隐患实体契约。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict

from .common import AiMode, Category, HazardStatus, ImageKind, Priority, Role, Severity


class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    name: str
    role: Role
    dept: str
    title: str = ""
    username: Optional[str] = None
    is_super: int = 0
    is_admin: int = 0
    is_supervisor: int = 0
    is_reviewer: int = 0
    org: str = ""
    status: str = "active"
    # 能力字段（auth_service 计算）：{can_manage_users, can_manage_config, can_view_audit,
    # can_view_reports, can_verify, can_dispatch, can_review_decide, can_request_review,
    # reviewer_active, review_owner}；供三端隐藏越权/不需要的入口。
    permissions: Optional[dict] = None


class AdminUser(User):
    """管理端账号返回：附管理范围标记与初始密码（仅在创建/重置密码时返回一次）。"""
    manager_id: Optional[int] = None
    manageable: bool = False
    account_level: str = "reporter"
    initial_password: Optional[str] = None


class Building(BaseModel):
    id: int
    name: str
    map_x: float
    map_y: float
    description: str


class HazardImage(BaseModel):
    id: int
    hazard_id: int
    file_path: str
    kind: ImageKind
    created_at: str


class Hazard(BaseModel):
    id: int
    code: str
    title: str
    description: str
    category: Category
    severity: Severity
    severity_reason: str
    building_id: int
    building_name: str
    location_detail: str
    status: HazardStatus
    priority: Priority = "normal"
    reporter_id: int
    reporter_name: str
    assignee_id: Optional[int] = None
    assignee_name: Optional[str] = None
    department: str
    deadline_hours: int
    deadline_at: str
    report_count: int
    merged_into_id: Optional[int] = None
    ai_mode: AiMode
    created_at: str
    updated_at: str
    closed_at: Optional[str] = None
    remaining_hours: Optional[float] = None
    overdue: Optional[bool] = None
    handle_hours: Optional[float] = None
    # 派生字段（不改表结构）：事件处于 processing 且最近一次 submitted/rejected 时间轴事件是 rejected
    # → 上次整改被验收驳回且尚未重新提交（处置人任务列表显示“已驳回”）。
    rectify_rejected: bool = False
    images: Optional[list[HazardImage]] = None


class TimelineEvent(BaseModel):
    id: int
    hazard_id: int
    actor_id: Optional[int] = None
    actor_name: str
    action: str
    content: str
    payload_json: Optional[str] = None
    created_at: str


class AiResult(BaseModel):
    summary: str
    hazards: list[str]
    actions: list[str]
    guideline_refs: list[str]
    risk: Optional[dict] = None
    plan: Optional[dict] = None
    advice: Optional[dict] = None
    recommendation: Optional[dict] = None
    temp_guide: Optional[dict] = None
    ai_generated: Optional[bool] = None
    ai_disclaimer: Optional[str] = None


class LastRectify(BaseModel):
    """最近一次被驳回的整改快照（由 get_hazard_detail 派生）。"""
    exist: bool = False
    note: str = ""
    images: list[HazardImage] = []
    reject_reason: str = ""
    submitted_at: str = ""


class SubmissionVersion(BaseModel):
    """一次整改提交的派生快照（由 get_hazard_detail 从时间轴/图片派生，不改表结构）。

    供审核端（主管/管理员）对比历次整改提交：文字差异 + 照片对比 + 历次版本切换。
    """
    version: int
    submitted_at: str
    note: str = ""
    images: list[HazardImage] = []
    rejected_reason: str = ""
    rejected_at: Optional[str] = None
    accepted: bool = False
    is_current: bool = False


class GuidanceData(BaseModel):
    """「完善建议」：默认规则生成，可选模型增强。"""
    suggestions: list[str]
    checklist: list[str] = []
    source: str = "rule"
    reason: str = ""


class HazardDetail(BaseModel):
    hazard: Hazard
    images: list[HazardImage]
    timeline: list[TimelineEvent]
    ai_result: Optional[AiResult] = None
    last_rectify: Optional[LastRectify] = None
    # 整改历次提交历史（按时间轴 submitted/rejected/closed 派生；从未提交过整改时为 []）。
    rectify_history: list[SubmissionVersion] = []


class NotificationItem(BaseModel):
    id: int
    user_id: int
    hazard_id: int
    type: str
    content: str
    is_read: int
    created_at: str
