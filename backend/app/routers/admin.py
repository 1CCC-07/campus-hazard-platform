"""管理端路由：账号增删改、阈值/模型提供方配置、审计查询/策略/归档、AI 疑问复核。

鉴权：所有接口要求 Bearer 令牌，身份来自令牌用户；请求体操作人字段须与令牌用户一致。
权限（最小权限，口径见 services/permissions.py）：
- 账号管理：超管 / 管理员 / 主管（按范围）；阈值 / 模型提供方 / 审计策略与归档维护：仅超管；
- 审计查询 / 报表：超管 / 管理员 / 主管（主管仅本部门范围）；
- 复核队列与复核决策：动态归属——存在启用复核员时由复核员处理，否则由主管处理，超管始终兜底；
- 发起复核请求：非纯复核员均可（上报人/处置人/主管/管理员），纯复核员不可。
所有变更均写入 audit_log。
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse

from .. import config, database
from ..core import audit_context
from ..core.errors import BizError, ok
from ..schemas import AdminUser, ApiResponse
from ..schemas.request import (
    AccountabilityDecisionRequest, AuditMaintenanceRequest, CreateUserRequest, ProviderModelsRequest,
    ProvidersRequest, ReviewDecisionBody, ReviewRequestBody, ThresholdsRequest, UpdateUserRequest,
)
from ..services import admin_service, audit_service, permissions, supervision
from .deps import AuthContext, ensure_actor, require_auth

router = APIRouter(tags=["管理端"])


def _require_super(auth: AuthContext) -> dict:
    """配置 / 模型提供方管理：仅超管（is_super）。"""
    u = auth.user
    if not permissions.is_super(u):
        raise BizError("无管理权限（仅超级管理员可操作）", 40300, 403)
    return u


def _require_manage_users(auth: AuthContext) -> dict:
    """账号管理：超管 / 管理员 / 主管（服务层再按目标范围校验）。"""
    u = auth.user
    if not permissions.can_manage_users(u):
        raise BizError("无账号管理权限", 40300, 403)
    return u


def _require_view_audit(auth: AuthContext) -> dict:
    """审计 / 报表：超管 / 管理员 / 主管（主管仅本部门范围）。"""
    u = auth.user
    if not permissions.can_view_audit(u):
        raise BizError("无管理权限", 40300, 403)
    return u


def _require_review_decide(conn, auth: AuthContext) -> dict:
    """复核队列 / 复核决策：动态归属（复核员优先，无复核员则主管，超管兜底）。"""
    u = auth.user
    if not permissions.can_review_decide(conn, u):
        raise BizError("无复核权限", permissions.REVIEW_FORBIDDEN_CODE, 403)
    return u


def _require_review_request(auth: AuthContext) -> dict:
    """发起复核请求：非纯复核员均可（纯复核员不可）。"""
    u = auth.user
    if not permissions.can_request_review(u):
        raise BizError("纯复核员不能发起复核请求", 40300, 403)
    return u


def _require_view_accountability(auth: AuthContext) -> dict:
    """问责记录 / 督办超时列表：超管或主管。"""
    u = auth.user
    if not permissions.can_view_accountability(u):
        raise BizError("无管理权限", 40300, 403)
    return u


def _require_confirm_accountability(auth: AuthContext) -> dict:
    """确认/否决问责记录：仅超管。"""
    u = auth.user
    if not permissions.can_confirm_accountability(u):
        raise BizError("仅超级管理员可以确认问责", 40300, 403)
    return u


# ---------------- 账号管理 ----------------
@router.get(f"{config.API_PREFIX}/admin/users", summary="账号列表（管理端）")
def api_admin_users(auth: AuthContext = Depends(require_auth)):
    _require_manage_users(auth)
    with database.get_conn() as conn:
        return ok(admin_service.list_users_for_actor(conn, auth.user))


@router.get(f"{config.API_PREFIX}/admin/account-groups", summary="账号分组（按部门）")
def api_admin_account_groups(auth: AuthContext = Depends(require_auth)):
    _require_manage_users(auth)
    with database.get_conn() as conn:
        return ok(admin_service.account_groups(conn, auth.user))


@router.post(f"{config.API_PREFIX}/admin/users", response_model=ApiResponse[AdminUser], summary="新增账号")
def api_admin_create_user(body: CreateUserRequest, auth: AuthContext = Depends(require_auth)):
    actor = _require_manage_users(auth)
    with database.get_conn() as conn:
        data = admin_service.create_user(conn, actor["id"], body.model_dump())
        return ok(data)


@router.patch(f"{config.API_PREFIX}/admin/users/{{user_id}}", response_model=ApiResponse[AdminUser], summary="更新账号")
def api_admin_update_user(user_id: int, body: UpdateUserRequest, auth: AuthContext = Depends(require_auth)):
    actor = _require_manage_users(auth)
    with database.get_conn() as conn:
        data = admin_service.update_user(conn, actor["id"], user_id, body.model_dump(exclude_unset=True))
        return ok(data)


@router.delete(f"{config.API_PREFIX}/admin/users/{{user_id}}", summary="删除账号")
def api_admin_delete_user(user_id: int, auth: AuthContext = Depends(require_auth)):
    actor = _require_manage_users(auth)
    with database.get_conn() as conn:
        return ok(admin_service.delete_user(conn, actor["id"], user_id))


# ---------------- 阈值配置 ----------------
@router.get(f"{config.API_PREFIX}/admin/config/thresholds", summary="读取阈值配置")
def api_get_thresholds(auth: AuthContext = Depends(require_auth)):
    _require_super(auth)
    with database.get_conn() as conn:
        return ok(admin_service.get_thresholds(conn))


@router.put(f"{config.API_PREFIX}/admin/config/thresholds", summary="更新阈值配置（超管）")
def api_put_thresholds(body: ThresholdsRequest, auth: AuthContext = Depends(require_auth)):
    actor = _require_super(auth)
    with database.get_conn() as conn:
        return ok(admin_service.set_thresholds(conn, actor["id"], body.values))


# ---------------- 模型提供方 ----------------
@router.get(f"{config.API_PREFIX}/admin/providers", summary="读取模型提供方")
def api_get_providers(auth: AuthContext = Depends(require_auth)):
    _require_super(auth)
    with database.get_conn() as conn:
        return ok(admin_service.get_providers(conn))


@router.put(f"{config.API_PREFIX}/admin/providers", summary="保存模型提供方（超管）")
def api_put_providers(body: ProvidersRequest, auth: AuthContext = Depends(require_auth)):
    actor = _require_super(auth)
    with database.get_conn() as conn:
        providers = [p.model_dump() for p in body.providers]
        return ok(admin_service.set_providers(conn, actor["id"], providers, body.active))


@router.post(f"{config.API_PREFIX}/admin/providers/models",
             summary="获取模型列表（仅超管；只读 POST，不落审计）")
def api_admin_provider_models(body: ProviderModelsRequest, auth: AuthContext = Depends(require_auth)):
    _require_super(auth)
    audit_context.mark_skip()  # 只读上游查询，不写业务数据/审计
    with database.get_conn() as conn:
        return ok(admin_service.list_provider_models(
            conn, provider_id=body.provider_id, base_url=body.base_url, api_key=body.api_key,
        ))


# ---------------- 审计 ----------------
@router.get(f"{config.API_PREFIX}/admin/audit", summary="审计日志（管理端）")
def api_admin_audit(limit: int = Query(default=100, ge=1, le=500),
                    target_type: Optional[str] = Query(default=None),
                    actor_id: Optional[int] = Query(default=None),
                    auth: AuthContext = Depends(require_auth)):
    _require_view_audit(auth)
    with database.get_conn() as conn:
        return ok(audit_service.list_audit(conn, auth.user, limit, target_type, actor_id))


@router.get(f"{config.API_PREFIX}/admin/audit/search", summary="审计检索（范围受限 + 多条件过滤 + 分页）")
def api_admin_audit_search(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor_id: Optional[int] = Query(default=None),
    hazard_id: Optional[int] = Query(default=None),
    action: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    auth: AuthContext = Depends(require_auth),
):
    _require_view_audit(auth)
    with database.get_conn() as conn:
        return ok(audit_service.search_audit(
            conn, auth.user, limit=limit, offset=offset, actor_id=actor_id, hazard_id=hazard_id,
            action=action, category=category, q=q, date_from=date_from, date_to=date_to,
        ))


@router.get(f"{config.API_PREFIX}/admin/audit/options", summary="审计筛选项（范围内 actors/hazards/actions/categories）")
def api_admin_audit_options(auth: AuthContext = Depends(require_auth)):
    _require_view_audit(auth)
    with database.get_conn() as conn:
        return ok(audit_service.audit_options(conn, auth.user))


@router.get(f"{config.API_PREFIX}/admin/audit/settings", summary="审计策略设置（仅超管）")
def api_admin_audit_settings(auth: AuthContext = Depends(require_auth)):
    _require_super(auth)
    with database.get_conn() as conn:
        return ok(audit_service.audit_policy_payload(conn))


@router.put(f"{config.API_PREFIX}/admin/audit/settings", summary="更新审计策略设置（仅超管）")
def api_admin_audit_settings_update(payload: Dict[str, Any], auth: AuthContext = Depends(require_auth)):
    actor = _require_super(auth)
    with database.get_conn() as conn:
        return ok(audit_service.set_audit_policy(conn, actor["id"], payload))


@router.post(f"{config.API_PREFIX}/admin/audit/maintenance", summary="审计归档/清理维护（仅超管，立即执行）")
def api_admin_audit_maintenance(body: Optional[AuditMaintenanceRequest] = None,
                                auth: AuthContext = Depends(require_auth)):
    actor = _require_super(auth)
    archive = True if body is None else bool(body.archive)
    cleanup = True if body is None else bool(body.cleanup)
    with database.get_conn() as conn:
        return ok(audit_service.audit_maintenance(conn, actor["id"], archive=archive, cleanup=cleanup))


@router.get(f"{config.API_PREFIX}/admin/audit/archives", summary="审计归档列表（仅超管）")
def api_admin_audit_archives(auth: AuthContext = Depends(require_auth)):
    _require_super(auth)
    with database.get_conn() as conn:
        return ok(audit_service.list_audit_archives(conn))


@router.get(f"{config.API_PREFIX}/admin/audit/archives/{{name}}/download",
            summary="下载审计归档文件（仅超管，防目录穿越）")
def api_admin_audit_archive_download(name: str, auth: AuthContext = Depends(require_auth)):
    _require_super(auth)
    with database.get_conn() as conn:
        path = audit_service.get_archive_file(conn, name)
    media = "application/gzip" if path.name.endswith(".gz") else "application/x-ndjson"
    return FileResponse(path=str(path), media_type=media, filename=path.name)


# ---------------- 安全报表 ----------------
@router.get(f"{config.API_PREFIX}/admin/reports/safety", summary="周期性安全报表+总结+AI建议")
def api_safety_report(days: int = Query(default=30, ge=1, le=365),
                      auth: AuthContext = Depends(require_auth)):
    from ..services.stats_service import safety_report
    _require_view_audit(auth)
    with database.get_conn() as conn:
        return ok(safety_report(conn, days))


# ---------------- AI 疑问复核 ----------------
@router.post(f"{config.API_PREFIX}/hazards/{{hazard_id}}/review-request", summary="对 AI 处置有疑问→提交人工复核")
def api_review_request(hazard_id: int, body: ReviewRequestBody, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.requester_id)
    _require_review_request(auth)
    with database.get_conn() as conn:
        return ok(admin_service.create_review_request(conn, hazard_id, auth.user_id, body.reason))


@router.get(f"{config.API_PREFIX}/reviews/mine", summary="本人发起的复核申请（仅本人；所有登录用户）")
def api_my_reviews(status: Optional[str] = Query(default=None),
                   auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(admin_service.list_my_reviews(conn, auth.user_id, status))


@router.post(f"{config.API_PREFIX}/reviews/{{review_id}}/withdraw", summary="撤回本人待审的复核申请")
def api_withdraw_review(review_id: int, auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        return ok(admin_service.withdraw_review(conn, review_id, auth.user_id))


@router.get(f"{config.API_PREFIX}/admin/reviews", summary="复核队列（有启用复核员→复核员；否则主管；超管兜底）")
def api_list_reviews(status: Optional[str] = Query(default=None),
                     auth: AuthContext = Depends(require_auth)):
    with database.get_conn() as conn:
        _require_review_decide(conn, auth)
        return ok(admin_service.list_reviews(conn, status))


@router.post(f"{config.API_PREFIX}/admin/reviews/{{review_id}}/decide", summary="复核处理（通过/驳回）")
def api_decide_review(review_id: int, body: ReviewDecisionBody, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.decider_id)
    with database.get_conn() as conn:
        _require_review_decide(conn, auth)
        return ok(admin_service.decide_review(conn, review_id, auth.user_id, body.approve, body.note))


# ---------------- 督办与问责 ----------------
@router.get(f"{config.API_PREFIX}/admin/accountability", summary="问责记录列表（超管/主管；可按状态筛选）")
def api_list_accountability(status: Optional[str] = Query(default=None),
                            auth: AuthContext = Depends(require_auth)):
    _require_view_accountability(auth)
    with database.get_conn() as conn:
        return ok(supervision.list_accountability(conn, status))


@router.post(f"{config.API_PREFIX}/admin/accountability/{{record_id}}/decide",
             summary="确认/否决问责记录（仅超管）")
def api_decide_accountability(record_id: int, body: AccountabilityDecisionRequest,
                              auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.operator_id)
    _require_confirm_accountability(auth)
    with database.get_conn() as conn:
        return ok(supervision.decide_accountability(conn, record_id, auth.user_id, body.approve, body.note))


@router.get(f"{config.API_PREFIX}/admin/supervision/overdue",
            summary="督办超时列表（超管/主管；reviewing 且已过时限，24h 去重提醒主管）")
def api_supervision_overdue(auth: AuthContext = Depends(require_auth)):
    _require_view_accountability(auth)
    with database.get_conn() as conn:
        return ok(supervision.overdue_supervision(conn, auth.user_id))
