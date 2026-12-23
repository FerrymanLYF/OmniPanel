"""NPC 挂念服务：固定驱力/张力/转换规则 + 动态挂念实例（不做任务板）。

规则（docs/npc挂念系统/挂念系统自动演化-2026年12月23日.md）：
- 固定层：角色驱力（drives）、挂念模板（worries）、事件转换规则（rules）与张力阈值；
- 动态层：每个 NPC 同时只存 1 条主挂念，初始由 initial 种子，运行时以数据库为准；
- 张力公式：tension = 角色权重 × 事件严重度 × 关系系数 × (紧迫度/100) − 已满足度；
- 三类转换：解决（玩家递对物品）、恶化/转移（事件规则与节拍自处理）；
- 所有数值由规则计算，文案由确定性模板生成，LLM 只负责转述。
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


def compute_tension(
    drive_weight: float,
    severity: float,
    relation_coeff: float,
    urgency: int,
    satisfied: float = 0.0,
) -> float:
    """挂念候选张力：角色权重 × 事件严重度 × 关系系数 × 紧迫度 − 已满足度。"""
    value = drive_weight * severity * relation_coeff * (max(0, min(100, urgency)) / 100.0)
    return round(value - satisfied, 4)


class WorryService:
    """挂念领域服务：种子、玩家赠予结算、事件驱动转移/恶化与节拍演化。"""

    def __init__(self, repository: XiuxianRepository, events=None) -> None:
        self.repository = repository
        self.relation_service = RelationService(repository)
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events
        # 事件驱动演化：监听 npc_death 等公开事件，按 rules 计算张力并转移/恶化
        self.events.subscribe(self.on_event)

    # ------------------------------------------------------------------ 内容
    @staticmethod
    def _find_template(config: dict, npc_id: str, worry_key: str) -> dict | None:
        for node in config.get("worries", []):
            if node.get("npc_id") == npc_id and node.get("key") == worry_key:
                return node
        return None

    @staticmethod
    def _row_from_template(
        npc_id: str, template: dict, cause_event: str = ""
    ) -> NpcWorry:
        return NpcWorry(
            npc_id=npc_id,
            worry_key=str(template["key"]),
            title=str(template["title"]),
            hint=str(template.get("hint", "")),
            stress=str(template.get("stress", "")),
            stage=STAGE_ACTIVE,
            urgency=int(template.get("urgency", 50) or 50),
            cause_event=cause_event,
            ticks_pending=0,
            updated_at=_now(),
        )

    def sync_content(self) -> int:
        """为缺少挂念行的 NPC 写入初始挂念；已有行不覆盖（运行时权威）。"""
        config = load_worries()
        initial = config.get("initial", {})
        for npc_id, key in initial.items():
            if self.repository.get_npc_worry(npc_id) is not None:
                continue
            template = self._find_template(config, npc_id, str(key))
            if template is None:
                continue
            self.repository.save_npc_worry(self._row_from_template(npc_id, template))
        return len(config.get("worries", []))

    # ------------------------------------------------------------------ 查询
    def current(self, npc_id: str) -> dict | None:
        """返回当前主挂念视图（仅 active 展示）；无记录或已落定返回 None。"""
        worry = self.repository.get_npc_worry(npc_id)
        if worry is None or worry.stage != STAGE_ACTIVE:
            return None
        return {
            "key": worry.worry_key,
            "title": worry.title,
            "hint": worry.hint,
            "stress": worry.stress,
            "stage": worry.stage,
            "urgency": worry.urgency,
            "cause_event": worry.cause_event,
        }

    # ------------------------------------------------------------------ 解决：玩家赠予
    def handle_gift(
        self,
        player_id: str,
        npc_id: str,
        item_id: str,
        extra_delta: int = 0,
    ) -> dict:
        """玩家递物品：按当前挂念的 accepts 规则结算；不满足时返回 applied=False 的规则反馈。"""
        config = load_worries()
        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            npc = self.repository.get_npc(npc_id)
            item = self.repository.get_item(item_id)
            item_name = item.name if item is not None else item_id
            if player is None or npc is None or item is None:
                return self._rejected(
                    "这东西递不出去。", "玩家想递东西，但没递成。"
                )

            worry = self.repository.get_npc_worry(npc_id)
            if worry is None or worry.stage != STAGE_ACTIVE:
                return self._rejected(
                    f"{npc.name}摆了摆手：「眼下没什么缺的，心意领了。」",
                    "玩家递来东西，你眼下并不缺，婉言推辞。",
                )

            template = self._find_template(config, npc_id, worry.worry_key)
            accept = None
            for row in (template or {}).get("accepts", []) or []:
                if row.get("item_id") == item_id:
                    accept = row
                    break
            if accept is None:
                return self._rejected(
                    f"{npc.name}没有接：「这不是我眼下缺的。」",
                    f"玩家递来{item_name}，你看了摇摇头，说这不是眼下缺的。",
                )

            inventory = self.repository.get_inventory_entry(player_id, item_id)
            if inventory is None or inventory.quantity < 1:
                return self._rejected(
                    f"你身上没有{item_name}。",
                    f"玩家说要给你{item_name}，但身上其实没有。",
                )

            remaining = inventory.quantity - 1
            self.repository.save_inventory_entry(
                InventoryEntry(player_id=player_id, item_id=item_id, quantity=remaining)
            )
            delta = int(accept.get("relation_delta", 0) or 0) + int(extra_delta or 0)
            relation = self.relation_service.apply_delta(player_id, npc_id, delta)

            from_key = worry.worry_key
            next_key = str((template or {}).get("on_resolved") or "")
            next_template = (
                self._find_template(config, npc_id, next_key) if next_key else None
            )
            if next_template is not None:
                self.repository.save_npc_worry(
                    self._row_from_template(npc_id, next_template, cause_event="gift")
                )
                to_key = next_key
                to_title = str(next_template["title"])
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
    def _rejected(text: str, brief: str) -> dict:
        return {
            "applied": False,
            "relation_delta": 0,
            "worry_from": "",
            "worry_to": "",
            "to_title": "",
            "text": text,
            "brief": brief,
        }

    # ------------------------------------------------------------------ 转移/恶化：事件驱动
    def on_event(self, player_id: str | None, event) -> None:
        """EventService 监听者：按 rules 计算张力，达到阈值则转移或恶化目标 NPC 挂念。"""
        config = load_worries()
        rules = config.get("rules", [])
        matched = [
            rule
            for rule in rules
            if rule.get("event") == event.type
            and self._matches(rule.get("match", {}), event.payload)
        ]
        if not matched:
            return
        threshold = float(config.get("tension_threshold", 0.35))
        drives = {
            (drive["npc_id"], drive["key"]): drive for drive in config.get("drives", [])
        }
        for rule in matched:
            target_npc = str(rule["target_npc"])
            npc = self.repository.get_npc(target_npc)
            if npc is None or npc.status != "alive":
                continue
            template = self._find_template(config, target_npc, str(rule["to_worry"]))
            if template is None:
                continue
            drive = drives.get((target_npc, str(template.get("drive_key"))))
            if drive is None:
                continue
            tension = compute_tension(
                float(drive.get("weight", 0)),
                float(rule.get("severity", 0)),
                float(rule.get("relation_coeff", 0)),
                int(template.get("urgency", 50) or 50),
            )
            if tension < threshold:
                continue
            self._apply_rule(rule, npc, template, event.type)

    @staticmethod
    def _matches(expected: dict, payload: dict) -> bool:
        for key, value in (expected or {}).items():
            if (payload or {}).get(key) != value:
                return False
        return True

    def _apply_rule(self, rule: dict, npc, template: dict, event_type: str) -> None:
        config = load_worries()
        with self.repository.transaction():
            current = self.repository.get_npc_worry(npc.id)
            current_active = current is not None and current.stage == STAGE_ACTIVE
            from_key = current.worry_key if current_active else ""
            op = str(rule.get("op"))
            to_key = str(rule["to_worry"])

            if op == "transfer":
                if current_active and current.worry_key == to_key:
                    return
                self.repository.save_npc_worry(
                    self._row_from_template(npc.id, template, cause_event=event_type)
                )
            elif op == "worsen" and current_active:
                delta = int(rule.get("urgency_delta", 10) or 0)
                current.urgency = min(100, int(current.urgency) + delta)
                current.cause_event = event_type
                current.updated_at = _now()
                self.repository.save_npc_worry(current)
                to_key = current.worry_key
            else:
                # 无主挂念时，恶化规则也需要一个落点：转入该候选挂念
                self.repository.save_npc_worry(
                    self._row_from_template(npc.id, template, cause_event=event_type)
                )

            self.events.emit(
                "worry_change",
                {
                    "npc_id": npc.id,
                    "npc_name": npc.name,
                    "from_key": from_key,
                    "to_key": to_key,
                    "reason": f"event:{rule['id']}",
                    "cause_event": event_type,
                    "text": str(rule.get("text", "")),
                },
            )

    # ------------------------------------------------------------------ 世界节拍：紧迫度演化与自处理
    def advance_tick(self, tick_seq: int) -> list:
        """世界节拍推进：每拍按模板抬升紧迫度；累计到 self_handle_ticks 由 NPC 自己处理。"""
        config = load_worries()
        changed = []
        for worry in self.repository.list_npc_worries():
            if worry.stage != STAGE_ACTIVE:
                continue
            template = self._find_template(config, worry.npc_id, worry.worry_key)
            if template is None:
                continue

            per_tick = int(template.get("urgency_per_tick", 2) or 0)
            if per_tick:
                worry.urgency = min(100, int(worry.urgency) + per_tick)

            threshold = int(template.get("self_handle_ticks", 0) or 0)
            if threshold <= 0:
                worry.updated_at = _now()
                self.repository.save_npc_worry(worry)
                continue

            worry.ticks_pending += 1
            if worry.ticks_pending < threshold:
                worry.updated_at = _now()
                self.repository.save_npc_worry(worry)
                continue

            npc = self.repository.get_npc(worry.npc_id)
            npc_name = npc.name if npc is not None else worry.npc_id
            from_key = worry.worry_key
            next_key = str(template.get("on_self_handled") or "")
            next_template = (
                self._find_template(config, worry.npc_id, next_key)
                if next_key
                else None
            )
            if next_template is not None:
                self.repository.save_npc_worry(
                    self._row_from_template(
                        worry.npc_id, next_template, cause_event="self"
                    )
                )
                to_key = next_key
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
                    "text": str(template.get("self_handled_event", "") or ""),
                    "tick_seq": tick_seq,
                },
            )
            changed.append(event)
        return changed
