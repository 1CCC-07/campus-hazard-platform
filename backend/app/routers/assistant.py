"""三端统一 AI 助手路由：问答与受限写操作（均要求 Bearer 令牌并校验请求体 user_id 与令牌一致）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import config, database
from ..core.errors import ok
from ..schemas import (
    ApiResponse, AssistantChatData, AssistantChatRequest, AssistantExecuteData, AssistantExecuteRequest,
)
from ..services import assistant as assistant_service
from .deps import AuthContext, ensure_actor, require_auth

router = APIRouter(tags=["AI 助手"])


@router.post(f"{config.API_PREFIX}/assistant/chat", response_model=ApiResponse[AssistantChatData],
             summary="助手问答（LLM 优先，规则兜底；可返回待确认动作提议）")
def api_assistant_chat(body: AssistantChatRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.user_id)
    with database.get_conn() as conn:
        history = [m.model_dump() for m in body.history]
        data = assistant_service.chat(conn, auth.user, body.message, history)
        return ok(data)


@router.post(f"{config.API_PREFIX}/assistant/execute", response_model=ApiResponse[AssistantExecuteData],
             summary="助手写操作执行（确认后调用，request_id 幂等）")
def api_assistant_execute(body: AssistantExecuteRequest, auth: AuthContext = Depends(require_auth)):
    ensure_actor(auth, body.user_id)
    return ok(assistant_service.execute(auth.user, body.model_dump()))
