"""NPC 挂念服务：状态驱动的主线索（不做任务板、不做失败判定）。

规则（docs/npc挂念系统-2026年12月23日.md）：
- 每个 NPC 同时只存 1 条主挂念，初始挂念由 content/worries.json 种子，运行时以数据库为准；
- 玩家介入（递对物品）→ 扣物品、加关系、挂念切到 next 或落定，写 worry_change 事件；
- 玩家不管 → 世界节拍累计 ticks_pending，达到 self_handle_ticks 后 NPC 自己处理并切到 self_handled_next；
- 所有文案由确定性模板生成，数值只由规则计算，LLM 不参与。
"""

from __future__ import annotations

from datetime import datetime

from app.modules.xiuxian.models.xiuxian import InventoryEntry, NpcWorry
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_worries
from app.modules.xiuxian.services.relation_service import RelationService

STAGE_ACTIVE = "active"
STAGE_RESOLVED = "resolved"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class WorryService:
    """挂念领域服务：种子、玩家赠予结算与世界节拍自处理。"""

    def __init__(self, repository: XiuxianRepository, events=None) -> None:
        self.repository = repository
        self.relation_service = RelationService(repository)
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    # ------------------------------------------------------------------ 内容
    def sync_content(self) -> int:
        """为缺少挂念行的 NPC 写入初始挂念；已有行不覆盖（运行时权威）。"""
        entries = load_worries()
        for entry in entries:
            if self.repository.get_npc_worry(entry["npc_id"]) is not None:
                continue
            self.repository.save_npc_worry(
                NpcWorry(
                    npc_id=entry["npc_id"],
                    worry_key=entry["key"],
                    title=entry["title"],
                    hint=entry.get("hint", ""),
                    stress=entry.get("stress", ""),
                    stage=STAGE_ACTIVE,
                    ticks_pending=0,
                    updated_at=_now(),
                )
            )
        return len(entries)

    def _definition(self, npc_id: str, worry_key: str) -> dict | None:
        for entry in load_worries():
            if entry["npc_id"] != npc_id:
                continue
            candidates = [entry] + [
                node
                for node in (entry.get("next"), entry.get("self_handled_next"))
                if isinstance(node, dict)
            ]
            for node in candidates:
                if node.get("key") == worry_key:
                    return entry
        return None

    @staticmethod
    def _current_node(entry: dict | None, worry_key: str) -> dict | None:
        if entry is None:
            return None
        if entry.get("key") == worry_key:
            return entry
        for field in ("next", "self_handled_next"):
            node = entry.get(field)
            if isinstance(node, dict) and node.get("key") == worry_key:
                return node
        return None

    def _next_node(self, entry: dict | None, worry_key: str, field: str) -> dict | None:
        if entry is None:
            return None
        if entry.get("key") == worry_key:
            node = entry.get(field)
            return node if isinstance(node, dict) else None
        return None

    # ------------------------------------------------------------------ 查询
    def current(self, npc_id: str) -> dict | None:
        """返回当前挂念视图（仅 active 展示）；无记录或已落定返回 None。"""
        worry = self.repository.get_npc_worry(npc_id)
        if worry is None or worry.stage != STAGE_ACTIVE:
            return None
        return {
            "key": worry.worry_key,
            "title": worry.title,
            "hint": worry.hint,
            "stress": worry.stress,
            "stage": worry.stage,
        }

    # ------------------------------------------------------------------ 玩家介入
    def handle_gift(
        self,
        player_id: str,
        npc_id: str,
        item_id: str,
        extra_delta: int = 0,
    ) -> dict:
        """玩家递物品：按当前挂念的 accepts 规则结算；不满足时返回 applied=False 的规则反馈。"""
        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            npc = self.repository.get_npc(npc_id)
            item = self.repository.get_item(item_id)
            item_name = item.name if item is not None else item_id
            if player is None or npc is None or item is None:
                return {
                    "applied": False,
                    "relation_delta": 0,
                    "worry_from": "",
                    "worry_to": "",
                    "to_title": "",
                    "text": "这东西递不出去。",
                    "brief": "玩家想递东西，但没递成。",
                }

            worry = self.repository.get_npc_worry(npc_id)
            if worry is None or worry.stage != STAGE_ACTIVE:
                return self._rejected(npc.name, item_name, "no_worry",
                                      f"{npc.name}摆了摆手：「眼下没什么缺的，心意领了。」",
                                      "玩家递来东西，你眼下并不缺，婉言推辞。")

            entry = self._definition(npc_id, worry.worry_key)
            node = self._current_node(entry, worry.worry_key)
            accept = None
            for row in (node or {}).get("accepts", []) or []:
                if row.get("item_id") == item_id:
                    accept = row
                    break
            if accept is None:
                return self._rejected(npc.name, item_name, "wrong_item",
                                      f"{npc.name}没有接：「这不是我眼下缺的。」",
                                      f"玩家递来{item_name}，你看了摇摇头，说这不是眼下缺的。")

            inventory = self.repository.get_inventory_entry(player_id, item_id)
            if inventory is None or inventory.quantity < 1:
                return self._rejected(npc.name, item_name, "missing_item",
                                      f"你身上没有{item_name}。",
                                      f"玩家说要给你{item_name}，但身上其实没有。")

            remaining = inventory.quantity - 1
            self.repository.save_inventory_entry(
                InventoryEntry(player_id=player_id, item_id=item_id, quantity=remaining)
            )
            delta = int(accept.get("relation_delta", 0) or 0) + int(extra_delta or 0)
            relation = self.relation_service.apply_delta(player_id, npc_id, delta)

            next_node = self._next_node(entry, worry.worry_key, "next")
            if next_node is None and node is not None:
                next_node = node.get("next") if isinstance(node.get("next"), dict) else None
            from_key = worry.worry_key
            if next_node is not None:
                self.repository.save_npc_worry(
                    NpcWorry(
                        npc_id=npc_id,
                        worry_key=str(next_node.get("key", "")),
                        title=str(next_node.get("title", "")),
                        hint=str(next_node.get("hint", "")),
                        stress=str(next_node.get("stress", "")),
                        stage=STAGE_ACTIVE,
                        ticks_pending=0,
                        updated_at=_now(),
                    )
                )
                to_key = str(next_node.get("key", ""))
                to_title = str(next_node.get("title", ""))
            else:
                worry.stage = STAGE_RESOLVED
                worry.ticks_pending = 0
                worry.updated_at = _now()
                self.repository.save_npc_worry(worry)
                to_key = ""
                to_title = ""

            self.events.emit(
                "worry_change",
                {
                    "npc_id": npc_id,
                    "npc_name": npc.name,
                    "from_key": from_key,
                    "to_key": to_key,
                    "reason": "gift",
                    "item_id": item_id,
                    "relation_value": relation.value,
                },
            )

            relation_text = f"关系 +{delta}，" if delta else ""
            if to_title:
                text = (
                    f"{npc.name}接过{item_name}，神色松了些。"
                    f"{relation_text}她的心事转成了「{to_title}」。"
                )
                brief = (
                    f"玩家把{item_name}递给你，你收下了，{relation_text.rstrip('，')}；"
                    f"你的挂念变成了「{to_title}」。"
                )
            else:
                text = f"{npc.name}接过{item_name}，神色松了些。{relation_text.rstrip('，')}。"
                brief = f"玩家把{item_name}递给你，你收下了，{relation_text.rstrip('，')}。"
            return {
                "applied": True,
                "relation_delta": delta,
                "worry_from": from_key,
                "worry_to": to_key,
                "to_title": to_title,
                "text": text,
                "brief": brief,
            }

    @staticmethod
    def _rejected(npc_name: str, item_name: str, reason: str, text: str, brief: str) -> dict:
        return {
            "applied": False,
            "relation_delta": 0,
            "worry_from": "",
            "worry_to": "",
            "to_title": "",
            "text": text,
            "brief": brief,
        }

    # ------------------------------------------------------------------ 世界节拍
    def advance_tick(self, tick_seq: int) -> list:
        """世界节拍推进：玩家没介入的挂念累计拍数，达阈值由 NPC 自己处理。"""
        changed = []
        for worry in self.repository.list_npc_worries():
            if worry.stage != STAGE_ACTIVE:
                continue
            entry = self._definition(worry.npc_id, worry.worry_key)
            if entry is None or entry.get("key") != worry.worry_key:
                continue
            threshold = int(entry.get("self_handle_ticks", 0) or 0)
            if threshold <= 0:
                continue
            worry.ticks_pending += 1
            if worry.ticks_pending < threshold:
                worry.updated_at = _now()
                self.repository.save_npc_worry(worry)
                continue

            npc = self.repository.get_npc(worry.npc_id)
            npc_name = npc.name if npc is not None else worry.npc_id
            next_node = self._next_node(entry, worry.worry_key, "self_handled_next")
            from_key = worry.worry_key
            if next_node is not None:
                self.repository.save_npc_worry(
                    NpcWorry(
                        npc_id=worry.npc_id,
                        worry_key=str(next_node.get("key", "")),
                        title=str(next_node.get("title", "")),
                        hint=str(next_node.get("hint", "")),
                        stress=str(next_node.get("stress", "")),
                        stage=STAGE_ACTIVE,
                        ticks_pending=0,
                        updated_at=_now(),
                    )
                )
                to_key = str(next_node.get("key", ""))
            else:
                worry.stage = STAGE_RESOLVED
                worry.ticks_pending = 0
                worry.updated_at = _now()
                self.repository.save_npc_worry(worry)
                to_key = ""

            event = self.events.emit(
                "worry_change",
                {
                    "npc_id": worry.npc_id,
                    "npc_name": npc_name,
                    "from_key": from_key,
                    "to_key": to_key,
                    "reason": "self",
                    "text": str(entry.get("self_handled_event", "") or ""),
                    "tick_seq": tick_seq,
                },
            )
            changed.append(event)
        return changed
