"""依赖装配：集中创建仓储与服务，供 Controller 通过 Depends 注入。"""

from __future__ import annotations

import logging
from functools import lru_cache

from app.core.config import Settings, load_settings
from app.modules.panel.repositories.panel_repository import JsonPanelRepository
from app.modules.panel.services.panel_service import PanelService
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatService
from app.modules.xiuxian.services.cultivation_service import CultivationService
from app.modules.xiuxian.services.death_service import DeathService
from app.modules.xiuxian.services.ego_service import EgoService
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inspect_service import InspectService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.idempotency_service import IdempotencyService
from app.modules.xiuxian.services.llm_narrator import Narrator, StubNarrator
from app.modules.xiuxian.services.llm_provider import create_narrator
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.panel_projection_service import PanelProjectionService
from app.modules.xiuxian.services.player_service import PlayerService
from app.modules.xiuxian.services.possession_service import PossessionService
from app.modules.xiuxian.services.quest_service import QuestService
from app.modules.xiuxian.services.relation_service import RelationService
from app.modules.xiuxian.services.story_service import StoryService
from app.modules.xiuxian.services.talk_service import TalkService
from app.modules.xiuxian.services.tick_service import TickService
from app.modules.xiuxian.services.trade_service import TradeService
from app.modules.xiuxian.services.world_reset_service import WorldResetService

logger = logging.getLogger("app.core.container")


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
    service.sync_stats()
    return service


@lru_cache(maxsize=1)
def get_narrator() -> Narrator:
    settings = get_settings()
    narrator = create_narrator(
        provider=settings.llm_provider,
        model=settings.llm_model,
        api_key_env=settings.llm_api_key_env,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout_seconds,
        strict=settings.llm_strict,
    )
    logger.info(
        "stage=llm active=%s configured_provider=%s",
        type(narrator).__name__,
        settings.llm_provider,
    )
    return narrator


def active_llm_name() -> str:
    """实际生效的叙事器名称，供就绪探针暴露（避免“配了真实模型却在跑 stub”无人察觉）。"""
    return "stub" if isinstance(get_narrator(), StubNarrator) else "openai_compatible"


@lru_cache(maxsize=1)
def get_player_service() -> PlayerService:
    return PlayerService(get_xiuxian_repository())


@lru_cache(maxsize=1)
def get_event_service() -> EventService:
    return EventService(get_xiuxian_repository())


@lru_cache(maxsize=1)
def get_inventory_service() -> InventoryService:
    service = InventoryService(get_xiuxian_repository(), get_event_service())
    service.sync_content()
    get_npc_service()  # 确保默认玩家已种子，背包再发初始物品
    service.ensure_seed()
    return service


@lru_cache(maxsize=1)
def get_idempotency_service() -> IdempotencyService:
    return IdempotencyService(get_xiuxian_repository())


@lru_cache(maxsize=1)
def get_move_service() -> MoveService:
    return MoveService(get_xiuxian_repository(), get_event_service())


@lru_cache(maxsize=1)
def get_relation_service() -> RelationService:
    return RelationService(get_xiuxian_repository())


@lru_cache(maxsize=1)
def get_story_service() -> StoryService:
    """V3 剧情规则引擎：唯一挂念/阶段/结局权威，LLM 仅做叙事。"""
    get_npc_service()  # 确保 V3 人物种子与默认玩家已就绪
    service = StoryService(
        get_xiuxian_repository(),
        get_event_service(),
        get_narrator(),
        get_inventory_service(),
        get_combat_service(),
        get_possession_service(),
    )
    service.sync_content()
    return service


@lru_cache(maxsize=1)
def get_ego_service() -> EgoService:
    """原我（灵魂）档案服务：确保默认玩家已种子后再读写建卡档案。"""
    get_npc_service()
    return EgoService(get_xiuxian_repository())


@lru_cache(maxsize=1)
def get_world_reset_service() -> WorldResetService:
    """在线世界重置：清空修仙世界库并重建 V3 初始开局。"""
    return WorldResetService(get_xiuxian_repository(), get_event_service())


@lru_cache(maxsize=1)
def get_talk_service() -> TalkService:
    get_npc_service()  # 确保 NPC 种子与 realm/profile 静态设定已同步
    return TalkService(
        get_xiuxian_repository(),
        get_narrator(),
        get_event_service(),
        get_story_service(),
    )


@lru_cache(maxsize=1)
def get_inspect_service() -> InspectService:
    get_npc_service()  # 确保旧库在首次观察前已同步 realm/profile
    return InspectService(get_xiuxian_repository(), get_story_service())


@lru_cache(maxsize=1)
def get_trade_service() -> TradeService:
    service = TradeService(
        get_xiuxian_repository(), get_inventory_service(), get_event_service()
    )
    service.sync_content()
    return service


@lru_cache(maxsize=1)
def get_tick_service() -> TickService:
    settings = get_settings()
    return TickService(
        get_xiuxian_repository(),
        retention_days=settings.event_retention_days,
        retention_max=settings.event_retention_max,
        story_service=get_story_service(),
    )


@lru_cache(maxsize=1)
def get_cultivation_service() -> CultivationService:
    return CultivationService(get_xiuxian_repository(), get_event_service())


@lru_cache(maxsize=1)
def get_death_service() -> DeathService:
    return DeathService(get_xiuxian_repository())


@lru_cache(maxsize=1)
def get_possession_service() -> PossessionService:
    return PossessionService(get_xiuxian_repository(), get_event_service())


@lru_cache(maxsize=1)
def get_combat_service() -> CombatService:
    return CombatService(get_xiuxian_repository(), get_event_service())


@lru_cache(maxsize=1)
def get_quest_service() -> QuestService:
    service = QuestService(
        get_xiuxian_repository(), get_inventory_service(), get_event_service()
    )
    service.sync_content()
    # 任务进度完全由已落库事件驱动：订阅一次即可，服务内部忽略 quest_* 自身事件
    get_event_service().subscribe(service.on_event)
    return service


@lru_cache(maxsize=1)
def get_panel_projection_service() -> PanelProjectionService:
    return PanelProjectionService(
        get_xiuxian_repository(),
        get_quest_service(),
        get_cultivation_service(),
        get_combat_service(),
        get_possession_service(),
    )
