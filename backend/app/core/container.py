"""依赖装配：集中创建仓储与服务，供 Controller 通过 Depends 注入。"""

from __future__ import annotations

from functools import lru_cache

from app.core.config import Settings, load_settings
from app.modules.panel.repositories.panel_repository import JsonPanelRepository
from app.modules.panel.services.panel_service import PanelService
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.npc_service import NpcService


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


@lru_cache(maxsize=1)
def get_panel_service() -> PanelService:
    return PanelService(JsonPanelRepository(get_settings()))


@lru_cache(maxsize=1)
def get_xiuxian_repository() -> SqliteXiuxianRepository:
    return SqliteXiuxianRepository(get_settings().world_db_path)


@lru_cache(maxsize=1)
def get_npc_service() -> NpcService:
    service = NpcService(get_xiuxian_repository())
    service.ensure_seed()
    return service


@lru_cache(maxsize=1)
def get_narrator() -> StubNarrator:
    return StubNarrator()
