"""面板投影服务：把玩家、关系与任务进度投影为面板 DTO。

约束：投影结果全部来自后端世界状态，前端不得据此前的局部值自行推算；
本服务不 import panel 模块的任何业务实现，仅复用相同的数据组织风格。
"""

from __future__ import annotations

from app.modules.xiuxian.dto.xiuxian_dto import PanelProjectionDTO, RelationViewDTO
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.llm_narrator import attitude_label


class PanelProjectionService:
    """只读投影服务，不修改任何世界状态。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def project(self, player_id: str) -> PanelProjectionDTO | None:
        player = self.repository.get_player(player_id)
        if player is None:
            return None

        relations = []
        for npc in self.repository.list_npcs():
            relation = self.repository.get_relation(player_id, npc.id)
            relations.append(
                RelationViewDTO(
                    npc_id=npc.id,
                    value=relation.value,
                    attitude=attitude_label(relation.value),
                )
            )

        return PanelProjectionDTO(
            player_id=player.id,
            name=player.name,
            x=player.x,
            y=player.y,
            realm=player.realm,
            stats=player.stats,
            conditions=player.conditions,
            task_progress=player.task_progress,
            relations=relations,
        )
