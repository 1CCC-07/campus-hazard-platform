"""隐患上报与处置流转路由（全部要求 Bearer 令牌，操作人取自令牌并校验请求体一致性）。"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile

from .. import config, database, services
from ..core.errors import BizError, ok
from ..schemas import (
    AcceptRequest, ApiResponse, CommentRequest, CreateHazardData, DispatchRequest, GuidanceData,
    GuidanceRequest, Hazard as HazardSchema, HazardDetail, PageResult, PriorityRequest, ReturnRequest,
    ReviewRequest, SuperviseRequest, TimelineEvent, WithdrawRequest,
)
from ..services import supervision
from .deps import AuthContext, ensure_actor, read_uploads, require_auth

router = APIRouter()


@router.post(f"{config.API_PREFIX}/hazards", response_model=ApiResponse[CreateHazardData],
             tags=["隐患上报"], summary="上报隐患（multipart/form-data）")
def api_create_hazard(
    description: str = Form(default="", description="隐患描述，必填，≤200 字"),
    building_id: int = Form(..., description="楼栋 ID"),
    location_detail: str = Form(default="", description="位置补充"),
    reporter_id: int = Form(..., description="上报人 ID（须与登录用户一致）"),
    images: List[UploadFile] = File(default=[], description="现场图片，最多 3 张"),
    auth: AuthContext = Depends(require_auth),
):
    ensure_actor(auth, reporter_id)
    if len(images) > config.MAX_IMAGES:
        raise BizError(f"最多上传 {config.MAX_IMAGES} 张图片", 40008, 400)
    uploads = read_uploads(images)
    with database.get_conn() as conn:
        data = services.create_hazard(conn, description, building_id, location_detail, auth.user_id, uploads)
        return ok(data)


@router.get(f"{config.API_PREFIX}/hazards", response_model=ApiResponse[PageResult[HazardSchema]],
            tags=["隐患查询"], summary="隐患列表（筛选 + 分页）")
def api_list_hazards(
    reporter_id: Optional[int] = Query(default=None),
    assignee_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None, description="单个状态或逗号分隔，如 dispatched,processing"),
    category: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    include_merged: bool = Query(default=False),
    auth: AuthContext = Depends(require_auth),
):
    with database.get_conn() as conn:
        data = services.list_hazards(conn, reporter_id, assignee_id, status, category, severity,
                                     page, size, include_merged)
        return ok(data)


@router.get(f"{config.API_PREFIX}/hazards/{{hazard_id}}", response_model=ApiResponse[HazardDetail],
            tags=["隐患查询"], summary="隐患详情（含图片、时间轴、AI 结论）")
def api_hazard_detail(hazard_id: int, auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(services.get_hazard_detail(conn, hazard_id))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/accept", response_model=ApiResponse[HazardSchema],
             tags=["处置流转"], summary="处置人接单")
def api_accept(hazard_id: int, body: AcceptRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.operator_id)
    with database.get_conn() as conn:
        return ok(services.accept_hazard(conn, hazard_id, auth.user_id))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/submit", response_model=ApiResponse[HazardSchema],
             tags=["处置流转"], summary="提交整改（multipart）")
def api_submit(
    hazard_id: int,
    note: str = Form(default="", description="整改说明，必填，≤200 字"),
    operator_id: int = Form(..., description="处置人 ID（须与登录用户一致）"),
    after_images: List[UploadFile] = File(default=[], description="整改后照片，1-3 张"),
    auth: AuthContext = Depends(require_auth),
):
    ensure_actor(auth, operator_id)
    if len(after_images) > config.MAX_IMAGES:
        raise BizError(f"最多上传 {config.MAX_IMAGES} 张整改后照片", 40024, 400)
    uploads = read_uploads(after_images)
    with database.get_conn() as conn:
        return ok(services.submit_rectify(conn, hazard_id, auth.user_id, note, uploads))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/review", response_model=ApiResponse[HazardSchema],
             tags=["处置流转"], summary="验收（通过/驳回；上报人本人回避）")
def api_review(hazard_id: int, body: ReviewRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.operator_id)
    with database.get_conn() as conn:
        return ok(services.review_hazard(conn, hazard_id, auth.user_id, body.decision, body.remark))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/comments", response_model=ApiResponse[TimelineEvent],
             tags=["处置流转"], summary="补充说明")
def api_comment(hazard_id: int, body: CommentRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.actor_id)
    with database.get_conn() as conn:
        return ok(services.comment_hazard(conn, hazard_id, auth.user_id, body.content))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/dispatch", response_model=ApiResponse[HazardSchema],
             tags=["处置流转"], summary="管理员人工派单/改派")
def api_dispatch(hazard_id: int, body: DispatchRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.operator_id)
    with database.get_conn() as conn:
        return ok(services.dispatch_hazard(conn, hazard_id, auth.user_id, body.assignee_id,
                                           body.department, body.deadline_hours, body.remark))


@router.patch(f"{config.API_PREFIX}/hazards/{{hazard_id}}/priority", response_model=ApiResponse[HazardSchema],
              tags=["处置流转"], summary="调整事件优先级（主管/管理员）")
def api_set_priority(hazard_id: int, body: PriorityRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.operator_id)
    with database.get_conn() as conn:
        return ok(services.set_priority(conn, hazard_id, auth.user_id, body.priority, body.remark))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/supervise",
             tags=["处置流转"], summary="督办提醒（主管/管理员；可同时申请问责）")
def api_supervise(hazard_id: int, body: SuperviseRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.operator_id)
    with database.get_conn() as conn:
        return ok(supervision.create_supervise(
            conn, hazard_id, auth.user_id, body.target_user_id, body.note,
            body.request_accountability, body.accountability_reason))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/guidance", response_model=ApiResponse[GuidanceData],
             tags=["处置流转"], summary="完善建议（默认规则，可选模型增强）")
def api_guidance(hazard_id: int, body: GuidanceRequest, auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(services.guidance_for(conn, hazard_id, body.operation, body.use_model))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/return", response_model=ApiResponse[HazardSchema],
             tags=["处置流转"], summary="管理员退回补充（必填原因；上报人本人回避）")
def api_return(hazard_id: int, body: ReturnRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.operator_id)
    with database.get_conn() as conn:
        return ok(services.return_hazard(conn, hazard_id, auth.user_id, body.reason))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/withdraw", response_model=ApiResponse[HazardSchema],
             tags=["处置流转"], summary="上报人撤回本人上报（待派单/已派未接/退回补充；多人合并主单保护）")
def api_withdraw(hazard_id: int, body: WithdrawRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.operator_id)
    with database.get_conn() as conn:
        return ok(services.withdraw_hazard(conn, hazard_id, auth.user_id))


@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/resubmit", response_model=ApiResponse[CreateHazardData],
             tags=["隐患上报"], summary="上报人重新上报已退回事件（multipart）")
def api_resubmit(
    hazard_id: int,
    reporter_id: int = Form(..., description="上报人 ID（须与登录用户一致）"),
    description: Optional[str] = Form(default=None, description="隐患描述，缺省沿用原文"),
    building_id: Optional[int] = Form(default=None, description="楼栋 ID，缺省沿用原值"),
    location_detail: Optional[str] = Form(default=None, description="位置补充，缺省沿用原值"),
    images: List[UploadFile] = File(default=[], description="补充现场图片，最多 3 张"),
    auth: AuthContext = Depends(require_auth),
):
    ensure_actor(auth, reporter_id)
    if len(images) > config.MAX_IMAGES:
        raise BizError(f"最多上传 {config.MAX_IMAGES} 张图片", 40008, 400)
    uploads = read_uploads(images)
    with database.get_conn() as conn:
        return ok(services.resubmit_hazard(conn, hazard_id, auth.user_id, description, building_id,
                                           location_detail, uploads))
