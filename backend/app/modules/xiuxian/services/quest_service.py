"""任务服务：状态机、事件驱动进度与奖励结算。

规则（docs/项目整体排期表.md M3-06）：
- 任务定义来自 content/quests.json，落库到 quests 表作为运行时权威；
- 状态机 available → active → completed / failed，非法转换抛 QuestError（接口转 400）；
- 进度只由已登记世界事件驱动（订阅 EventService），不接受前端上报的进度；
- 奖励在 report（交付）时由后端结算：灵石、物品（经 InventoryService）与关系值；
- 限时任务在玩家互动或查询任务时按 tick_seq 判定超时，自动置 failed 并写事件。
"""

from __future__ import annotations

from datetime import datetime

from app.modules.xiuxian.models.xiuxian import PlayerQuest, Quest
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_quests
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.relation_service import RelationService

STATUS_AVAILABLE = "available"
STATUS_ACTIVE = "active"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"

TERMINAL_STATUSES = (STATUS_COMPLETED, STATUS_FAILED)
OBJECTIVE_FILTERS = ("npc_id", "item_id", "direction", "action")


class QuestError(ValueError):
    """任务规则违规（任务不存在、非法状态转换、目标未完成等）。"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class QuestService:
    """任务领域服务：所有状态与奖励都由服务端计算并落库。"""

    def __init__(
        self,
        repository: XiuxianRepository,
        inventory_service: InventoryService,
        events=None,
    ) -> None:
        self.repository = repository
        self.inventory_service = inventory_service
        self.relation_service = RelationService(repository)
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    # ------------------------------------------------------------------ 内容
    def sync_content(self) -> int:
        """把 content/quests.json 同步到 quests 表，并清理已从内容中移除的旧任务。"""
        entries = load_quests()
        valid_ids = {entry["id"] for entry in entries}
        with self.repository.transaction():
            for quest in self.repository.list_quests():
                if quest.id not in valid_ids:
                    self.repository.delete_player_quests(quest.id)
                    self.repository.delete_quest(quest.id)
            for entry in entries:
                self.repository.upsert_quest(
                    Quest(
                        id=entry["id"],
                        name=entry["name"],
                        description=entry.get("description", ""),
                        giver_npc_id=entry.get("giver_npc_id", ""),
                        objective=entry["objective"],
                        rewards=entry.get("rewards", {}),
                        prerequisite_quest_id=entry.get("prerequisite_quest_id"),
                        time_limit_ticks=int(entry.get("time_limit_ticks", 0)),
                    )
                )
        return len(entries)

    # ------------------------------------------------------------------ 查询
    def view(self, player_id: str) -> dict | None:
        """任务视图：先结算超时，再返回全部任务与玩家状态；玩家不存在返回 None。"""
        if self.repository.get_player(player_id) is None:
            return None
        self._expire_overdue(player_id)
        return {"player_id": player_id, "quests": self.entries(player_id)}

    def entries(self, player_id: str) -> list[dict]:
        """只读投影：不做超时结算，供面板等纯读场景复用。"""
        result: list[dict] = []
        for quest in self.repository.list_quests():
            entry = self.repository.get_player_quest(player_id, quest.id)
            result.append(self._build_entry(player_id, quest, entry))
        return result

    # ------------------------------------------------------------------ 状态机
    def accept(self, player_id: str, quest_id: str) -> dict | None:
        """接取任务；玩家不存在返回 None，规则违规抛 QuestError。"""
        with self.repository.transaction():
            if self.repository.get_player(player_id) is None:
                return None
            quest = self._require_quest(quest_id)
            current = self.repository.get_player_quest(player_id, quest_id)
            status = current.status if current else STATUS_AVAILABLE
            if status in TERMINAL_STATUSES:
                raise QuestError(f"任务已结束（{status}），不能重复接取")
            if status == STATUS_ACTIVE:
                raise QuestError("任务已在进行中")
            if not self._prerequisite_met(player_id, quest):
                raise QuestError("前置任务未完成")

            tick = self._current_tick()
            now = _now()
            entry = PlayerQuest(
                player_id=player_id,
                quest_id=quest.id,
                status=STATUS_ACTIVE,
                progress=0,
                target=self._target_of(quest),
                accepted_tick=tick,
                deadline_tick=tick + quest.time_limit_ticks
                if quest.time_limit_ticks > 0
                else 0,
                accepted_at=now,
                updated_at=now,
            )
            self.repository.save_player_quest(entry)
            self.events.emit(
                "quest_accept",
                {
                    "player_id": player_id,
                    "quest_id": quest.id,
                    "name": quest.name,
                    "target": entry.target,
                    "deadline_tick": entry.deadline_tick,
                },
                player_id=player_id,
            )
            return self._build_entry(player_id, quest, entry)

    def report(self, player_id: str, quest_id: str) -> dict | None:
        """交付任务：目标达成后结算奖励并置 completed；玩家不存在返回 None。"""
        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return None
            quest = self._require_quest(quest_id)
            self._expire_overdue(player_id)
            entry = self.repository.get_player_quest(player_id, quest_id)
            if entry is None or entry.status == STATUS_AVAILABLE:
                raise QuestError("任务尚未接取")
            if entry.status in TERMINAL_STATUSES:
                raise QuestError(f"任务已结束（{entry.status}），不能重复交付")
            if entry.progress < entry.target:
                raise QuestError("任务目标尚未完成")

            rewards = self._grant_rewards(player, quest)
            entry.status = STATUS_COMPLETED
            entry.updated_at = _now()
            self.repository.save_player_quest(entry)
            self.events.emit(
                "quest_complete",
                {
                    "player_id": player_id,
                    "quest_id": quest.id,
                    "name": quest.name,
                    "rewards": rewards,
                },
                player_id=player_id,
            )
            return {
                "ok": True,
                "quest": self._build_entry(player_id, quest, entry),
                "rewards": rewards,
            }

    def fail(self, player_id: str, quest_id: str, reason: str = "") -> dict | None:
        """把进行中的任务置为 failed；玩家不存在返回 None，非法转换抛 QuestError。"""
        with self.repository.transaction():
            if self.repository.get_player(player_id) is None:
                return None
            quest = self._require_quest(quest_id)
            entry = self.repository.get_player_quest(player_id, quest_id)
            if entry is None or entry.status == STATUS_AVAILABLE:
                raise QuestError("任务尚未接取")
            if entry.status in TERMINAL_STATUSES:
                raise QuestError(f"任务已结束（{entry.status}），不能重复结算")
            self._mark_failed(entry, reason)
            return self._build_entry(player_id, quest, entry)

    # ------------------------------------------------------------------ 事件驱动
    def on_event(self, player_id: str | None, event) -> None:
        """EventService 监听者：按事件类型与过滤条件推进任务进度。"""
        if player_id is None or event.type.startswith("quest_"):
            return
        with self.repository.transaction():
            if not self.repository.list_player_quests(player_id):
                return
            self._expire_overdue(player_id)
            for entry in self.repository.list_player_quests(player_id):
                if entry.status != STATUS_ACTIVE:
                    continue
                quest = self.repository.get_quest(entry.quest_id)
                if quest is None:
                    continue
                if quest.objective.get("event_type") != event.type:
                    continue
                if not self._matches(quest.objective, event.payload):
                    continue
                target = entry.target or self._target_of(quest)
                progress = min(target, entry.progress + 1)
                if progress == entry.progress:
                    continue
                entry.progress = progress
                entry.updated_at = _now()
                self.repository.save_player_quest(entry)
                self.events.emit(
                    "quest_progress",
                    {
                        "player_id": player_id,
                        "quest_id": quest.id,
                        "progress": entry.progress,
                        "target": target,
                        "event_type": event.type,
                    },
                    player_id=player_id,
                )

    # ------------------------------------------------------------------ 内部
    def _require_quest(self, quest_id: str) -> Quest:
        quest = self.repository.get_quest(quest_id)
        if quest is None:
            raise QuestError(f"任务不存在：{quest_id}")
        return quest

    def _target_of(self, quest: Quest) -> int:
        return max(1, int(quest.objective.get("count", 1)))

    @staticmethod
    def _matches(objective: dict, payload: dict) -> bool:
        for key in OBJECTIVE_FILTERS:
            expected = objective.get(key)
            if expected is not None and payload.get(key) != expected:
                return False
        return True

    def _prerequisite_met(self, player_id: str, quest: Quest) -> bool:
        if not quest.prerequisite_quest_id:
            return True
        previous = self.repository.get_player_quest(
            player_id, quest.prerequisite_quest_id
        )
        return previous is not None and previous.status == STATUS_COMPLETED

    def _current_tick(self) -> int:
        raw = self.repository.get_state("tick_seq")
        if raw is None:
            return 0
        try:
            return int(raw)
        except ValueError:
            return 0

    def _expire_overdue(self, player_id: str) -> None:
        """限时任务超过 deadline_tick 自动失败；不限时（deadline=0）不处理。"""
        tick = self._current_tick()
        if tick <= 0:
            return
        for entry in self.repository.list_player_quests(player_id):
            if entry.status != STATUS_ACTIVE or entry.deadline_tick <= 0:
                continue
            if tick >= entry.deadline_tick:
                self._mark_failed(entry, reason="任务超时")

    def _mark_failed(self, entry: PlayerQuest, reason: str) -> None:
        entry.status = STATUS_FAILED
        entry.updated_at = _now()
        self.repository.save_player_quest(entry)
        self.events.emit(
            "quest_fail",
            {
                "player_id": entry.player_id,
                "quest_id": entry.quest_id,
                "reason": reason,
            },
            player_id=entry.player_id,
        )

    def _grant_rewards(self, player, quest: Quest) -> dict:
        """结算奖励：灵石、物品与关系值全部由服务端写入。"""
        rewards = quest.rewards or {}
        stones = int(rewards.get("spirit_stones", 0) or 0)
        if stones:
            player.spirit_stones += stones
            self.repository.save_player(player)

        granted_items: list[dict] = []
        for row in rewards.get("items", []) or []:
            quantity = int(row.get("quantity", 1))
            self.inventory_service.grant(
                player.id, str(row["item_id"]), quantity, silent=True
            )
            granted_items.append(
                {"item_id": str(row["item_id"]), "quantity": quantity}
            )

        relation_value: int | None = None
        relation = rewards.get("relation")
        if isinstance(relation, dict) and relation.get("npc_id"):
            updated = self.relation_service.apply_delta(
                player.id, str(relation["npc_id"]), int(relation.get("delta", 0))
            )
            relation_value = updated.value

        return {
            "spirit_stones": stones,
            "items": granted_items,
            "relation_value": relation_value,
        }

    def _build_entry(
        self, player_id: str, quest: Quest, entry: PlayerQuest | None
    ) -> dict:
        status = entry.status if entry else STATUS_AVAILABLE
        target = entry.target if entry and entry.target else self._target_of(quest)
        progress = entry.progress if entry else 0
        return {
            "quest_id": quest.id,
            "name": quest.name,
            "description": quest.description,
            "giver_npc_id": quest.giver_npc_id,
            "status": status,
            "progress": progress,
            "target": target,
            "objective": quest.objective,
            "rewards": quest.rewards,
            "prerequisite_quest_id": quest.prerequisite_quest_id,
            "time_limit_ticks": quest.time_limit_ticks,
            "accepted_at": entry.accepted_at if entry else "",
            "deadline_tick": entry.deadline_tick if entry else 0,
            "can_accept": status == STATUS_AVAILABLE
            and self._prerequisite_met(player_id, quest),
            "can_report": status == STATUS_ACTIVE and progress >= target,
        }
