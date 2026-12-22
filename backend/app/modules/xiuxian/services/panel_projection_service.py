"""面板投影服务：把玩家、关系、任务、修炼、战斗与魂穿投影为面板 DTO。

约束：投影结果全部来自后端世界状态，前端不得据此前的局部值自行推算；
本服务不 import panel 模块的任何业务实现，仅复用相同的数据组织风格。
"""

from __future__ import annotations

from app.modules.xiuxian.dto.xiuxian_dto import (
    InventoryItemDTO,
    PanelProjectionDTO,
    RelationViewDTO,
)
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.llm_narrator import attitude_label


class PanelProjectionService:
    """只读投影服务，不修改任何世界状态（任务/修炼/战斗/魂穿均只读）。"""

    def __init__(
        self,
        repository: XiuxianRepository,
        quest_service=None,
        cultivation_service=None,
        combat_service=None,
        possession_service=None,
    ) -> None:
        self.repository = repository
        self.quest_service = quest_service
        self.cultivation_service = cultivation_service
        self.combat_service = combat_service
        self.possession_service = possession_service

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
            hp=player.hp,
            max_hp=player.max_hp,
            spirit_stones=player.spirit_stones,
            relations=relations,
            inventory=self._project_inventory(player_id),
            quests=self._project_quests(player_id),
            cultivation=self._project_cultivation(player_id),
            combat=self._project_combat(player_id),
            possession_state=self._project_possession(player_id)[0],
            possession=self._project_possession(player_id)[1],
            golden_fingers=self._project_golden_fingers(player_id),
        )

    def _project_cultivation(self, player_id: str) -> dict | None:
        if self.cultivation_service is None:
            return None
        return self.cultivation_service.view(player_id)

    def _project_combat(self, player_id: str) -> dict | None:
        if self.combat_service is None:
            return None
        state = self.combat_service.current(player_id)
        return state.get("combat") if state else None

    def _project_possession(self, player_id: str) -> tuple[str, dict | None]:
        if self.possession_service is None:
            return "native", None
        view = self.possession_service.view(player_id)
        if view is None:
            return "native", None
        return view["state"], view["possession"]

    def _project_golden_fingers(self, player_id: str) -> list[str]:
        if self.cultivation_service is None:
            return []
        view = self.cultivation_service.view(player_id)
        return view["golden_fingers"] if view else []

    def _project_quests(self, player_id: str) -> list[dict]:
        if self.quest_service is None:
            return []
        return self.quest_service.entries(player_id)

    def _project_inventory(self, player_id: str) -> list[InventoryItemDTO]:
        items: list[InventoryItemDTO] = []
        for entry in self.repository.list_inventory(player_id):
            item = self.repository.get_item(entry.item_id)
            if item is None:
                continue
            items.append(
                InventoryItemDTO(
                    item_id=item.id,
                    name=item.name,
                    kind=item.kind,
                    description=item.description,
                    quantity=entry.quantity,
                    effect=item.effect,
                )
            )
        return items
