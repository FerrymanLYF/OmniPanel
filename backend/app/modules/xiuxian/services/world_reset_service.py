"""世界重置服务：在线清空世界库并重新种子化 V3 开局，供网页端重置按钮调用。

边界：
- 仅操作修仙世界 SQLite 库，不触碰面板模块 JSON 数据；
- 清空与重建在服务进程内完成（不删除数据库文件），避免重启后端；
- 重置会同时清空 player_ego 原我档案，回到开局后重新弹出建卡页；
- 重建顺序与启动种子一致：NPC/玩家 → 物品与背包 → 剧情状态 → 商店/任务内容。
"""

from __future__ import annotations

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.quest_service import QuestService
from app.modules.xiuxian.services.story_service import StoryService
from app.modules.xiuxian.services.trade_service import TradeService


class WorldResetService:
    """在线重置世界：清空所有存档并重建 V3 初始世界。"""

    def __init__(self, repository: XiuxianRepository, events=None) -> None:
        self.repository = repository
        if events is None:
            events = EventService(repository)
        self.events = events

    def reset(self) -> dict:
        with self.repository.transaction():
            self.repository.clear_world_data()

        npc_service = NpcService(self.repository)
        npc_service.ensure_seed()
        npc_service.sync_stats()

        inventory = InventoryService(self.repository, self.events)
        inventory.sync_content()
        inventory.ensure_seed()

        story = StoryService(
            self.repository,
            self.events,
            narrator=None,
            inventory_service=inventory,
        )
        story.sync_content()

        TradeService(self.repository, inventory, self.events).sync_content()
        QuestService(self.repository, inventory, self.events).sync_content()

        player = self.repository.get_player("player_default")
        npcs = self.repository.list_npcs()
        return {
            "ok": True,
            "message": "世界已重置，回到陈平开局。",
            "player_id": player.id if player is not None else "player_default",
            "player_name": player.name if player is not None else "陈平",
            "npc_count": len(npcs),
            "tick_seq": 0,
        }
