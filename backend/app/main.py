"""FastAPI 入口：装配 app、中间件、异常处理、路由与静态资源。

启动：python -m uvicorn app.main:app
文档：/docs  网页版：/
静态托管：/api/v1 路由与 /uploads 之后挂载 / -> 仓库根 web/（html=True）；
web/ 目录缺失时 / 回退跳转 /docs。旧版 backend/web 已下线。
"""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import config, database, seed as seed_module
from .core import audit_context
from .core.errors import BizError
from .routers import buildings, dashboard, hazards, meta, notifications, sensors, users
from .routers import auth as auth_router
from .routers import admin as admin_router
from .routers import insight as insight_router
from .routers import assistant as assistant_router
from .services import audit_service

_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    database.init_db()
    if config.AUTO_SEED:
        with database.get_conn() as conn:
            count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if count == 0:
            seed_module.seed(with_images=True)
    # 启动时按审计策略做一次留存/归档维护（失败不影响启动）
    try:
        with database.get_conn() as conn:
            audit_service.enforce_audit_policy(conn)
    except Exception:  # noqa: BLE001
        pass
    yield


app = FastAPI(
    title="校园隐患随手拍与处置闭环 · 后端服务",
    description="HarmonyOS 客户端 + 管理看板共用的 REST API。统一返回 {code, message, data}，code=0 为成功。",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)


@app.get('/docs', include_in_schema=False, response_class=HTMLResponse)
def local_docs():
    # 默认文档页依赖外部脚本和样式；公开版只展示当前服务的接口定义。
    from .local_docs import render
    return render(app.openapi())


app.add_middleware(
    CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_credentials=False,
    allow_methods=["*"], allow_headers=["*"],
)


@app.middleware("http")
async def audit_fallback_middleware(request: Request, call_next):
    """写请求兜底留痕：显式审计未覆盖的新增写接口自动补 http.* 记录（不重复、不含请求体）。"""
    path = request.url.path
    method = request.method
    track = method in _MUTATING_METHODS and path.startswith(config.API_PREFIX)
    scope = audit_context.begin_scope() if track else None
    token = audit_context.set_scope(scope) if track else None
    try:
        response = await call_next(request)
    except Exception:
        if track:
            audit_context.reset_scope(token)
        raise
    if track and not scope["audited"] and not scope["skip"] and response.status_code < 400:
        actor = scope.get("actor")
        try:
            with database.get_conn() as conn:
                audit_service.record_audit(
                    conn,
                    int(actor["id"]) if actor else None,
                    f"http.{method.lower()}", "api", None,
                    {"method": method, "path": path, "status": response.status_code},
                    actor_name=str(actor.get("name") or "") if actor else "",
                    actor_dept=str(actor.get("dept") or "") if actor else "",
                )
        except Exception:  # noqa: BLE001 - 兜底留痕失败不影响业务响应
            pass
    if track:
        audit_context.reset_scope(token)
    try:
        audit_service.auto_enforce_pending()
    except Exception:  # noqa: BLE001
        pass
    return response


def _json_error(code: int, message: str, http_status: int) -> JSONResponse:
    return JSONResponse(status_code=http_status, content={"code": code, "message": message, "data": None})


@app.exception_handler(BizError)
async def biz_error_handler(_request: Request, exc: BizError) -> JSONResponse:
    return _json_error(exc.code, exc.message, exc.http_status)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    msg = "参数校验失败"
    if errors:
        first = errors[0]
        loc = ".".join(str(x) for x in first.get("loc", []) if x not in ("body", "query", "path"))
        msg = f"参数校验失败：{loc or '请求'} {first.get('msg', '')}".strip()
    return _json_error(42200, msg, 422)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    messages = {404: "接口或资源不存在", 405: "请求方法不允许"}
    return _json_error(exc.status_code * 100, messages.get(exc.status_code, str(exc.detail)), exc.status_code)


@app.exception_handler(Exception)
async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, sqlite3.Error):
        return _json_error(50001, "服务繁忙，请稍后重试", 500)
    return _json_error(50000, "服务器内部错误", 500)


for _router in (users.router, buildings.router, hazards.router, notifications.router,
                dashboard.router, meta.router, auth_router.router, admin_router.router, insight_router.router,
                assistant_router.router, sensors.router):
    app.include_router(_router)

config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(config.UPLOAD_DIR)), name="uploads")

# 静态根托管：必须在 API 路由与 /uploads 之后挂载，避免遮蔽 /api/v1、/uploads 与 /docs。
if config.WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(config.WEB_DIR), html=True), name="web")
else:  # pragma: no cover
    @app.get("/")
    def _root():
        return RedirectResponse(url="/docs")
