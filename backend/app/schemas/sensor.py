"""传感器与模拟读数契约（新增文件，避免改动既有 request.py）。"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


class Sensor(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    code: str
    name: str
    type: str
    type_label: str = ""
    building_id: Optional[int] = None
    building_name: str = ""
    location: str = ""
    unit: str = ""
    value: Optional[float] = None
    threshold: Optional[float] = None
    status: str = "normal"
    status_label: str = ""
    simulated: bool = True
    enabled: bool = True
    last_reading_at: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""


class SensorReading(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    sensor_id: int
    value: float
    status: str = "normal"
    status_label: str = ""
    simulated: bool = True
    created_at: str


class SensorReadingsData(BaseModel):
    sensor: Sensor
    items: list[SensorReading] = []


class SensorSimulateData(BaseModel):
    sensor: Sensor
    reading: SensorReading


class SensorBulkSimulateData(BaseModel):
    sensors: list[Sensor] = []
    readings: list[SensorReading] = []
    simulated: int = 0
    sensor_count: int = 0
    count: int = 1


class SensorDeleteData(BaseModel):
    deleted: bool = True
    id: int
    code: str = ""
    name: str = ""


class SensorCreateRequest(BaseModel):
    """新增传感器：name / type 必填；building_id 或 building_name 可选；code 缺省自动生成。"""
    name: str = ""
    type: str = ""
    building_id: Optional[Any] = None
    building_name: str = ""
    location: str = ""
    unit: str = ""
    threshold: Optional[Any] = None
    value: Optional[Any] = None
    code: str = ""
    simulated: Any = True
    enabled: Any = True


class SensorUpdateRequest(BaseModel):
    """更新传感器：仅更新显式传入的字段（显式 null 可清空 threshold / building）。"""
    model_config = ConfigDict(extra="forbid")  # 不可静默丢弃主管在 threshold 之外夹带的字段
    name: Optional[Any] = None
    type: Optional[Any] = None
    building_id: Optional[Any] = None
    building_name: Optional[Any] = None
    location: Optional[Any] = None
    unit: Optional[Any] = None
    threshold: Optional[Any] = None
    enabled: Optional[Any] = None


class SensorThresholdAccount(BaseModel):
    id: int
    name: str
    username: str
    dept: str
    role_label: str
    granted: bool


class SensorThresholdDelegationTarget(BaseModel):
    id: int
    name: str
    username: str
    dept: str
    role_label: str
    manager_id: Optional[int] = None
    delegation_status: str
    delegation_id: Optional[int] = None


class SensorThresholdDelegation(BaseModel):
    id: int
    applicant_id: int
    applicant_name: str = ""
    applicant_username: str = ""
    target_user_id: int
    target_name: str = ""
    target_username: str = ""
    dept: str = ""
    status: str
    note: str = ""
    decided_by: Optional[int] = None
    decided_by_name: str = ""
    decided_at: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""


class SensorThresholdAccess(BaseModel):
    can_edit: bool
    can_grant: bool
    can_create_delete: bool
    can_request_delegation: bool
    can_review_delegation: bool
    accounts: list[SensorThresholdAccount]
    delegation_targets: list[SensorThresholdDelegationTarget]
    delegations: list[SensorThresholdDelegation]


class SensorThresholdGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    granted: StrictBool


class SensorThresholdDelegationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_user_id: StrictInt


class SensorThresholdDelegationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: StrictBool
    note: str = Field(default="", max_length=200)


class SimulateRequest(BaseModel):
    """单条模拟：value / status 均可省略；省略时按类型与阈值随机生成并计算状态。"""
    value: Optional[Any] = None
    status: Optional[Any] = None


class SimulateAllRequest(BaseModel):
    """批量模拟：count 为每个启用传感器生成的读数条数（1-10，默认 1）。"""
    count: Any = 1
