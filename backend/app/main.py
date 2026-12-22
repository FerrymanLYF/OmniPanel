"""OmniPanel FastAPI 入口：挂载各领域模块路由、CORS、在线 Swagger 与世界节拍调度。

模块化约定：各功能模块位于 app/modules/<module>/，模块之间不直接 import
彼此的业务代码，数据交互统一通过 FastAPI 接口完成。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import load_settings
from app.core.container import get_narrator, get_tick_service
from app.core.rate_limit import RateLimitMiddleware
from app.modules.panel.controllers.panel_controller import router as panel_router
from app.modules.xiuxian.controllers.xiuxian_controller import router as xiuxian_router
from app.modules.xiuxian.controllers.xiuxian_controller import mvp_router as xiuxian_mvp_router
from app.modules.xiuxian.services.content_loader import validate_content
from app.modules.xiuxian.services.scheduler_state import SchedulerState

settings = load_settings()

logger = logging.getLogger("app.xiuxian.scheduler")
error_logger = logging.getLogger("app.core.error")


async def _tick_loop(interval_seconds: int) -> None:
    """周期性驱动世界节拍；单次异常不终止调度，重启后自动恢复。"""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await asyncio.to_thread(get_tick_service().run_tick)
        except Exception as error:  # noqa: BLE001 - 调度循环不得因单次失败中断
            logger.warning("stage=tick loop_error=%s", error)


async def _startup_compensation() -> None:
    """启动补偿：停机期间世界停摆，重启时最多补跑一次节拍，避免重复补偿。"""
    try:
        service = get_tick_service()
        state = SchedulerState(service.repository)
        removed = await asyncio.to_thread(service.prune_events)
        if removed:
            logger.info("stage=tick startup_prune removed=%s", removed)
        if state.claim_startup_compensation():
            await asyncio.to_thread(service.run_tick)
            logger.info("stage=tick startup_compensation=done")
    except Exception as error:  # noqa: BLE001 - 补偿失败不影响服务启动
        logger.warning("stage=tick startup_compensation_error=%s", error)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 内容配置启动校验：任一项缺失/非法即抛错，服务直接启动失败，不进入半可用状态
    summary = validate_content()
    logger.info("stage=startup content_validated=%s", summary)
    # 叙事器初始化：strict 模式缺密钥/缺 model 在此直接失败；默认回落 stub 并留告警
    narrator = get_narrator()
    logger.info("stage=startup llm_active=%s", type(narrator).__name__)
    task: asyncio.Task | None = None
    await _startup_compensation()
    if settings.tick_enabled and settings.tick_interval_seconds > 0:
        task = asyncio.create_task(_tick_loop(settings.tick_interval_seconds))
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


app = FastAPI(
    title="OmniPanel API",
    description="OmniPanel 模块化后端接口：面板模块 + 真实修仙 OL（在线 Swagger）",
    version=settings.version,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if settings.rate_limit_enabled:
    app.add_middleware(
        RateLimitMiddleware,
        max_requests=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """未捕获异常统一脱敏：响应只给通用提示，堆栈只进服务端日志。"""
    error_logger.exception(
        "stage=error path=%s method=%s type=%s",
        request.url.path,
        request.method,
        type(exc).__name__,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "服务器内部错误，请联系管理员"},
    )

app.include_router(panel_router)
app.include_router(xiuxian_router)
app.include_router(xiuxian_mvp_router)
