"""Pydantic 契约兼容导出：保持 `from app.schemas import X` 可用。"""
from __future__ import annotations

from .ai import AiResult, CreateHazardData, DispatchInfo  # noqa: F401
from .assistant import (  # noqa: F401
    AssistantAction, AssistantChatData, AssistantChatRequest, AssistantExecuteData,
    AssistantExecuteRequest, AssistantMessage,
)
from .auth import LoginData  # noqa: F401
from .common import (  # noqa: F401
    AiMode, ApiResponse, Category, HazardStatus, ImageKind, PageResult, Priority, Role, Severity,
)
from .hazard import (  # noqa: F401
    AdminUser, Building, GuidanceData, Hazard, HazardDetail, HazardImage, LastRectify, NotificationItem,
    TimelineEvent, User,
)
from .request import (  # noqa: F401
    AcceptRequest, AccountabilityDecisionRequest, CommentRequest, DispatchRequest, GuidanceRequest,
    PriorityRequest, ResubmitRequest, ReturnRequest, ReviewRequest, SuperviseRequest, WithdrawRequest,
)
from .sensor import (  # noqa: F401
    Sensor, SensorBulkSimulateData, SensorCreateRequest, SensorDeleteData, SensorReadingsData,
    SensorReading, SensorSimulateData, SensorThresholdAccess, SensorThresholdDelegation,
    SensorThresholdDelegationDecision, SensorThresholdDelegationRequest,
    SensorThresholdGrantRequest, SensorUpdateRequest, SimulateAllRequest, SimulateRequest,
)
