"""传感器路由（需 Bearer 令牌）。

权限（口径见 services/permissions.py，服务层再次校验）：
- 管理层可读和增删点位；普通编辑与模拟仅超管 / 管理员；
- 阈值默认仅超管，可直接授权管理员和主管，有限转授生效期间员工可读及单改阈值；
- 写操作显式审计；读取与幂等命中不审计。
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Optional

from fastapi import APIRouter, Depends, Query

from .. import config, database
from ..core.errors import ok
from ..schemas import (
    ApiResponse, Sensor, SensorBulkSimulateData, SensorCreateRequest, SensorDeleteData,
    SensorReadingsData, SensorSimulateData, SensorThresholdAccess, SensorThresholdDelegation,
    SensorThresholdDelegationDecision, SensorThresholdDelegationRequest,
    SensorThresholdGrantRequest, SensorUpdateRequest, SimulateAllRequest, SimulateRequest,
)
from ..services import auth_service, sensor_delegation, sensor_service
from .deps import AuthContext, require_auth

router = APIRouter(tags=["传感器"])


@contextmanager
def _sensor_transaction(auth: AuthContext, *, read_only: bool = False):
    # 依赖校验和取得写锁之间可能发生停用、角色变更或撤权，不能沿用旧的 auth.user。
    with database.get_conn() as conn:
        if read_only:
            conn.execute("BEGIN")
        else:
            database.begin_immediate(conn)
        yield conn, auth_service.validate_token(conn, auth.token)


@router.get(f"{config.API_PREFIX}/sensors/threshold-access", response_model=ApiResponse[SensorThresholdAccess],
            summary="查看本人阈值修改权限（仅超管返回可授权账号）")
def api_sensor_threshold_access(auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth, read_only=True) as (conn, actor):
        return ok(sensor_service.get_threshold_access(conn, actor))


@router.put(f"{config.API_PREFIX}/sensors/threshold-access/{{user_id}}",
            response_model=ApiResponse[SensorThresholdAccess], summary="授予或收回阈值修改权限（仅超管）")
def api_set_sensor_threshold_access(user_id: int, body: SensorThresholdGrantRequest,
                                    auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_service.set_threshold_access(conn, actor, user_id, body.granted))


@router.get(f"{config.API_PREFIX}/sensors/threshold-access/delegations",
            response_model=ApiResponse[list[SensorThresholdDelegation]],
            summary="查看阈值转授申请（按角色裁剪）")
def api_list_threshold_delegations(auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth, read_only=True) as (conn, actor):
        return ok(sensor_delegation.list_delegations(conn, actor))


@router.post(f"{config.API_PREFIX}/sensors/threshold-access/delegations",
             response_model=ApiResponse[SensorThresholdDelegation],
             summary="已获阈值授权的主管申请转授给直属普通员工")
def api_create_threshold_delegation(body: SensorThresholdDelegationRequest,
                                    auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_delegation.create_delegation(conn, actor, body.target_user_id))


@router.post(f"{config.API_PREFIX}/sensors/threshold-access/delegations/{{delegation_id}}/withdraw",
             response_model=ApiResponse[SensorThresholdDelegation],
             summary="申请人撤回待审的阈值转授申请")
def api_withdraw_threshold_delegation(delegation_id: int, auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_delegation.withdraw_delegation(conn, actor, delegation_id))


@router.post(f"{config.API_PREFIX}/sensors/threshold-access/delegations/{{delegation_id}}/decide",
             response_model=ApiResponse[SensorThresholdDelegation],
             summary="超管审批阈值转授申请（不可自审）")
def api_decide_threshold_delegation(delegation_id: int, body: SensorThresholdDelegationDecision,
                                    auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_delegation.decide_delegation(
            conn, actor, delegation_id, body.approve, body.note))


@router.post(f"{config.API_PREFIX}/sensors/threshold-access/delegations/{{delegation_id}}/revoke",
             response_model=ApiResponse[SensorThresholdDelegation],
             summary="超管撤销已生效的阈值转授权")
def api_revoke_threshold_delegation(delegation_id: int, auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_delegation.revoke_delegation(conn, actor, delegation_id))


@router.get(f"{config.API_PREFIX}/sensors", response_model=ApiResponse[list[Sensor]],
            summary="传感器列表（支持楼栋 / 状态 / 类型 / 关键词过滤）")
def api_list_sensors(
    building_id: Optional[int] = Query(default=None, description="楼栋 ID"),
    status: Optional[str] = Query(default=None, description="normal / warning / alarm / offline"),
    type: Optional[str] = Query(default=None, description="类型：smoke/gas/temperature/water/electric/co2 等"),
    q: Optional[str] = Query(default=None, description="关键词：编号 / 名称 / 位置 / 楼栋 / 类型"),
    auth: AuthContext = Depends(require_auth),
):
    with _sensor_transaction(auth, read_only=True) as (conn, actor):
        return ok(sensor_service.list_sensors(conn, actor, building_id, status, type, q))


@router.post(f"{config.API_PREFIX}/sensors/simulate", response_model=ApiResponse[SensorBulkSimulateData],
             summary="一键模拟：所有启用传感器各生成 count 条读数")
def api_simulate_sensors(body: Optional[SimulateAllRequest] = None,
                         auth: AuthContext = Depends(require_auth)):
    count = body.count if body is not None else 1
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_service.simulate_all_sensors(conn, actor, count))


@router.post(f"{config.API_PREFIX}/sensors", response_model=ApiResponse[Sensor],
             summary="管理层新增传感器（非空初始阈值需额外授权）")
def api_create_sensor(body: SensorCreateRequest, auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_service.create_sensor(conn, actor, body.model_dump()))


@router.get(f"{config.API_PREFIX}/sensors/{{sensor_id}}/readings",
            response_model=ApiResponse[SensorReadingsData], summary="传感器读数历史（最新在前）")
def api_sensor_readings(
    sensor_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    auth: AuthContext = Depends(require_auth),
):
    with _sensor_transaction(auth, read_only=True) as (conn, actor):
        return ok(sensor_service.get_sensor_readings(conn, actor, sensor_id, limit))


@router.patch(f"{config.API_PREFIX}/sensors/{{sensor_id}}", response_model=ApiResponse[Sensor],
              summary="更新传感器（获授权主管和员工仅可单独修改阈值）")
def api_update_sensor(sensor_id: int, body: SensorUpdateRequest,
                      auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_service.update_sensor(
            conn, actor, sensor_id, body.model_dump(exclude_unset=True)))


@router.delete(f"{config.API_PREFIX}/sensors/{{sensor_id}}", response_model=ApiResponse[SensorDeleteData],
               summary="删除传感器及读数（超管 / 管理员 / 部门主管）")
def api_delete_sensor(sensor_id: int, auth: AuthContext = Depends(require_auth)):
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_service.delete_sensor(conn, actor, sensor_id))


@router.post(f"{config.API_PREFIX}/sensors/{{sensor_id}}/simulate",
             response_model=ApiResponse[SensorSimulateData],
             summary="模拟单条读数（仅超管 / 管理员；可指定 value / status）")
def api_simulate_sensor(sensor_id: int, body: Optional[SimulateRequest] = None,
                        auth: AuthContext = Depends(require_auth)):
    payload = body.model_dump(exclude_unset=True) if body is not None else {}
    with _sensor_transaction(auth) as (conn, actor):
        return ok(sensor_service.simulate_sensor(
            conn, actor, sensor_id, payload.get("value"), payload.get("status")))
