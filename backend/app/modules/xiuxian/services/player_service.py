"""玩家聚合服务：组装玩家完整状态、附近 NPC 与地图元数据（M1 单一状态源）。"""

from __future__ import annotations

from app.modules.xiuxian.dto.xiuxian_dto import (
    MapMetaDTO,
    NpcBriefDTO,
    PlayerViewDTO,
)
from app.modules.xiuxian.models.xiuxian import Player
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.move_service import (
    GRID_HEIGHT,
    GRID_WIDTH,
    blocked_cells_grid,
)

# MVP 新手村为单一场景（10×10 全图），附近半径取整图对角线量级，保证 3 位 NPC 均可交互
NEARBY_RADIUS = max(GRID_WIDTH, GRID_HEIGHT)


class PlayerService:
    """只依赖仓储协议，不调用 LLM；附近 NPC 关系与态度由后端投影。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def get_player(self, player_id: str) -> Player | None:
        return self.repository.get_player(player_id)

    def build_view(self, player_id: str) -> PlayerViewDTO | None:
        player = self.repository.get_player(player_id)
        if player is None:
            return None

        nearby = self._nearby_npcs(player)
        return PlayerViewDTO(
            id=player.id,
            name=player.name,
            x=player.x,
            y=player.y,
            realm=player.realm,
            stats=player.stats,
            conditions=player.conditions,
            task_progress=player.task_progress,
            nearby_npcs=nearby,
            map=MapMetaDTO(
                width=GRID_WIDTH,
                height=GRID_HEIGHT,
                blocked=blocked_cells_grid(),
            ),
        )

    def _nearby_npcs(self, player: Player) -> list[NpcBriefDTO]:
        result: list[NpcBriefDTO] = []
        for npc in self.repository.list_npcs():
            if max(abs(npc.x - player.x), abs(npc.y - player.y)) > NEARBY_RADIUS:
                continue
            relation = self.repository.get_relation(player.id, npc.id)
            result.append(NpcBriefDTO.from_model(npc, relation, player_id=player.id))
        return result
