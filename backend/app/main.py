"""OmniPanel FastAPI 入口：挂载各领域模块路由、CORS 与在线 Swagger。

模块化约定：各功能模块位于 app/modules/<module>/，模块之间不直接 import
彼此的业务代码，数据交互统一通过 FastAPI 接口完成。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import load_settings
from app.modules.panel.controllers.panel_controller import router as panel_router
from app.modules.xiuxian.controllers.xiuxian_controller import router as xiuxian_router

settings = load_settings()

app = FastAPI(
    title="OmniPanel API",
    description="OmniPanel 模块化后端接口：面板模块 + 真实修仙 OL 地基（在线 Swagger）",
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
app.include_router(xiuxian_router)
