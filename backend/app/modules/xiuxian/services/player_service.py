"""玩家聚合服务：组装玩家完整状态、附近 NPC 与地图元数据（M1 单一状态源）。

M5-01 追加多玩家接入：列表、按模板创建（出生点/属性来自 content/player.json），
所有查询与变更都以 player_id 为隔离键，不存在跨玩家读取。
"""

from __future__ import annotations

import uuid

from app.modules.xiuxian.dto.xiuxian_dto import (
    MapMetaDTO,
    NpcBriefDTO,
    PlayerSummaryDTO,
    PlayerViewDTO,
)
from app.modules.xiuxian.models.xiuxian import Player
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_player
from app.modules.xiuxian.services.move_service import (
    blocked_cells_grid,
    grid_size,
)

NAME_MAX_LENGTH = 16


class PlayerError(ValueError):
    """玩家创建规则违规（重名、名称长度非法等）。"""


def nearby_radius() -> int:
    """MVP 新手村为单一场景，附近半径取整图对角线量级，保证 3 位 NPC 均可交互。"""
    width, height = grid_size()
    return max(width, height)


class PlayerService:
    """只依赖仓储协议，不调用 LLM；附近 NPC 关系与态度由后端投影。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def get_player(self, player_id: str) -> Player | None:
        return self.repository.get_player(player_id)

    # ------------------------------------------------------------------ 多玩家
    def list_players(self) -> list[PlayerSummaryDTO]:
        """玩家列表：只暴露名字、境界与位置等公共字段。"""
        return [
            PlayerSummaryDTO.from_model(player)
            for player in self.repository.list_players()
        ]

    def create_player(self, name: str | None = None) -> PlayerSummaryDTO:
        """按内容模板创建新玩家；重名或名称超长抛 PlayerError。"""
        template = load_player()
        candidate = (name or "").strip()
        if candidate and len(candidate) > NAME_MAX_LENGTH:
            raise PlayerError(f"名字不得超过 {NAME_MAX_LENGTH} 个字符")
        if candidate and any(
            player.name == candidate for player in self.repository.list_players()
        ):
            raise PlayerError("已有同名修士，请换一个名字")
        if not candidate:
            candidate = f"散修{len(self.repository.list_players()) + 1}"

        player = Player(**template).model_copy(
            update={
                "id": f"player_{uuid.uuid4().hex[:8]}",
                "name": candidate,
                "cultivation": 0,
            }
        )
        self.repository.save_player(player)
        return PlayerSummaryDTO.from_model(player)

    def build_view(self, player_id: str) -> PlayerViewDTO | None:
        player = self.repository.get_player(player_id)
        if player is None:
            return None

        width, height = grid_size()
        nearby = self._nearby_npcs(player, nearby_radius())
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
                width=width,
                height=height,
                blocked=blocked_cells_grid(),
            ),
        )

    def _nearby_npcs(self, player: Player, radius: int) -> list[NpcBriefDTO]:
        result: list[NpcBriefDTO] = []
        observed_ids = self.repository.list_observed_npc_ids(player.id)
        for npc in self.repository.list_npcs():
            if max(abs(npc.x - player.x), abs(npc.y - player.y)) > radius:
                continue
            relation = self.repository.get_relation(player.id, npc.id)
            if npc.id in observed_ids:
                discovery = "observed"
            elif self.repository.list_dialogues(player.id, npc.id, limit=1):
                discovery = "met"
            else:
                discovery = "none"
            result.append(
                NpcBriefDTO.from_model(
                    npc,
                    relation,
                    player_id=player.id,
                    has_shop=bool(self.repository.list_shop_stock(npc.id)),
                    discovery=discovery,
                )
            )
        return result
