"""请求级审计上下文：让显式审计与中间件兜底在同一请求内共享状态。

实现要点：
- middleware 为每个写请求创建一个可变 dict 作为 scope，并放入 ContextVar；
- 同步端点在线程池中执行时 ContextVar 是浅拷贝，但 scope 对象本身被共享，
  所以端点里的 ``record_audit`` 与 ``require_auth`` 对 scope 的写入对 middleware 可见；
- ``mark_audited()``：显式审计已落库，中间件不再补兜底记录；
- ``mark_skip()``：确认本次 POST 只读/未产生写入（如问答、指引、幂等命中），中间件不补记录。
"""
from __future__ import annotations

from contextvars import ContextVar
from typing import Any, Dict, Optional

_SCOPE: ContextVar[Optional[Dict[str, Any]]] = ContextVar("campus_audit_scope", default=None)


def begin_scope() -> Dict[str, Any]:
    return {"audited": False, "skip": False, "actor": None}


def set_scope(scope: Optional[Dict[str, Any]]):
    return _SCOPE.set(scope)


def reset_scope(token) -> None:
    _SCOPE.reset(token)


def current_scope() -> Optional[Dict[str, Any]]:
    return _SCOPE.get()


def set_actor(user: Optional[Dict[str, Any]]) -> None:
    scope = _SCOPE.get()
    if scope is not None and user:
        scope["actor"] = user


def mark_audited() -> None:
    scope = _SCOPE.get()
    if scope is not None:
        scope["audited"] = True


def mark_skip() -> None:
    scope = _SCOPE.get()
    if scope is not None:
        scope["skip"] = True
