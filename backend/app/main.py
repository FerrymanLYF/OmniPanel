"""OmniPanel FastAPI 入口：注册分层路由、CORS 与在线 Swagger。"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.controllers.panel_controller import router as panel_router
from app.core.config import load_settings

settings = load_settings()

app = FastAPI(
    title="OmniPanel API",
    description="通用角色状态与系统信息面板后端接口（在线 Swagger）",
    version=settings.version,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(panel_router)
