"""依赖装配：集中创建仓储与服务，供 Controller 通过 Depends 注入。"""

from __future__ import annotations

from functools import lru_cache

from app.core.config import Settings, load_settings
from app.repositories.panel_repository import JsonPanelRepository
from app.services.panel_service import PanelService


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


@lru_cache(maxsize=1)
def get_panel_service() -> PanelService:
    return PanelService(JsonPanelRepository(get_settings()))
