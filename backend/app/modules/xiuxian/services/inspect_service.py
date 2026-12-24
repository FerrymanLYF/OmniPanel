"""观察服务：按规则把 NPC 的权威状态整理成结构化信息（只读，不调用 LLM）。

边界：
- 信息全部来自数据库与内容配置，禁止编造未登记的设定；
- 文案由确定性模板拼接，后续如需润色只能替换表达，不得改动事实字段。
"""

from __future__ import annotations

from app.modules.xiuxian.dto.xiuxian_dto import (
    InspectDTO,
    NpcBodySlotDTO,
    NpcCarryItemDTO,
)
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_items, load_npcs
from app.modules.xiuxian.services.death_service import DeathService
from app.modules.xiuxian.services.llm_narrator import attitude_label

APPEARANCE_KEYS = ("gender", "attire", "features")
BODY_SLOTS = (
    ("upper", "上身"),
    ("lower", "下身"),
    ("shoes", "鞋子"),
    ("hand", "手里"),
    ("carry", "随身"),
)


class InspectService:
    """只读观察服务：聚合 NPC 身份、状态、目标、挂念、关系与魂穿资格。"""

    def __init__(self, repository: XiuxianRepository, story_service=None) -> None:
        self.repository = repository
        self.story_service = story_service

    def inspect(self, player_id: str, npc_id: str) -> InspectDTO | None:
        if self.repository.get_player(player_id) is None:
            return None
        npc = self.repository.get_npc(npc_id)
        if npc is None:
            return None

        relation = self.repository.get_relation(player_id, npc_id)
        attitude = attitude_label(relation.value)
        profile = dict(getattr(npc, "profile", None) or {})
        appearance = {
            key: str(profile[key]).strip()
            for key in APPEARANCE_KEYS
            if str(profile.get(key, "")).strip()
        }
        realm = getattr(npc, "realm", "") or "炼气一层"
        # 观察是玩家动作：首次成功观察幂等记录，用于渐进式信息解锁
        self.repository.mark_npc_observed(player_id, npc_id)

        alive = npc.status == "alive"
        if alive:
            status_label = "状态正常"
            possession_eligible = False
            possession_note = "尚在人世，无法魂穿。"
        else:
            status_label = "已经故去"
            pool = {
                entry["npc_id"]
                for entry in DeathService(self.repository).pool()["npcs"]
            }
            possession_eligible = npc_id in pool
            possession_note = (
                "躯体尚在，可尝试魂穿。"
                if possession_eligible
                else "躯体已不可接管。"
            )

        worry = None
        secondary_worry = None
        story_hints: list[str] = []
        if self.story_service is not None:
            worry = self.story_service.main_worry(npc_id)
            secondary_worry = self.story_service.secondary_worry(npc_id)
            story_hints = self.story_service.inspect_hints(player_id, npc_id)
            self.story_service.note_observe(player_id, npc_id)

        mood_label = ""
        if not alive:
            mood_label = "已经故去"
        elif self.story_service is not None:
            mood_label = self.story_service.inspect_mood(npc_id)
        if not mood_label:
            mood_label = attitude

        observation = self._observation_text(
            npc=npc,
            appearance=appearance,
            alive=alive,
            hints=story_hints,
            attitude=attitude,
        )
        lines = [observation]
        body = self._body_panel(player_id, npc_id)

        return InspectDTO(
            npc_id=npc.id,
            name=npc.name,
            role=npc.role,
            realm=realm,
            status=npc.status,
            status_label=status_label,
            current_goal=npc.current_goal,
            relation_value=relation.value,
            attitude=attitude,
            profile=profile,
            appearance=appearance,
            observed=True,
            worry=worry,
            secondary_worry=secondary_worry,
            story_hints=story_hints,
            possession_eligible=possession_eligible,
            possession_note=possession_note,
            observation=observation,
            mood_label=mood_label,
            lines=lines,
            body=body,
        )

    def _body_panel(self, player_id: str, npc_id: str) -> list[NpcBodySlotDTO]:
        """按玩家认知投影 NPC 身上五槽位：明面物直接可见，隐藏物需已解锁或已发现。"""
        story = self.repository.get_story_player(player_id) or {}
        known_facts = set(story.get("known_facts") or [])
        known_dynamic = self.repository.get_npc_item_knowledge(player_id, npc_id)

        loadout: dict = {}
        for entry in load_npcs():
            if entry.get("id") == npc_id:
                loadout = entry.get("loadout") or {}
                break

        items_by_id = {entry["id"]: entry for entry in load_items()}
        dynamic_rows = self.repository.list_npc_items(npc_id)

        slots: list[NpcBodySlotDTO] = []
        for slot_key, label in BODY_SLOTS:
            items: list[NpcCarryItemDTO] = []
            for static_item in loadout.get(slot_key) or []:
                tier = static_item.get("tier", "open")
                concealed = tier == "concealed"
                if concealed and static_item.get("requires") not in known_facts:
                    continue
                items.append(
                    NpcCarryItemDTO(
                        key=str(static_item.get("key", "")),
                        name=str(static_item.get("name", "")),
                        description=str(static_item.get("desc", "")),
                        concealed=concealed,
                        quantity=1,
                        source="content",
                    )
                )
            for row in dynamic_rows:
                if row.get("slot", "carry") != slot_key:
                    continue
                meta = items_by_id.get(row["item_id"])
                if meta is None:
                    continue
                concealed = bool(row.get("concealed"))
                item_key = f"item:{row['id']}"
                if concealed and row.get("giver_player_id") != player_id and (
                    item_key not in known_dynamic
                ):
                    continue
                items.append(
                    NpcCarryItemDTO(
                        key=item_key,
                        name=str(meta.get("name", "")),
                        description=str(meta.get("description", "")),
                        concealed=concealed,
                        quantity=int(row.get("quantity", 1)),
                        source="gift",
                    )
                )
            slots.append(NpcBodySlotDTO(key=slot_key, label=label, items=items))
        return slots

    @classmethod
    def _observation_text(
        cls,
        *,
        npc,
        appearance: dict[str, str],
        alive: bool,
        hints: list[str],
        attitude: str,
    ) -> str:
        """把可感知现象拼成一段自然语言；不写数值、内部挂念与魂穿权限。"""
        pronoun = cls._pronoun(appearance.get("gender", ""))
        parts: list[str] = []
        appearance_line = cls._appearance_line(appearance)
        if not alive:
            parts.append(f"{npc.name}已经故去。")
            if appearance_line:
                parts.append(appearance_line)
        else:
            parts.append(appearance_line or f"{npc.name}就站在近旁。")
        goal = str(getattr(npc, "current_goal", "") or "").strip()
        if goal:
            parts.append(f"{pronoun}此刻正{goal}。")
        for raw_hint in hints:
            hint = str(raw_hint or "").strip()
            if not hint:
                continue
            if not hint.endswith(("。", "！", "？", "…")):
                hint += "。"
            parts.append(hint)
        parts.append(cls._attitude_line(pronoun, attitude))
        return "".join(parts)

    @staticmethod
    def _attitude_line(pronoun: str, attitude: str) -> str:
        if attitude == "友善":
            return f"{pronoun}看你的眼神缓和了些。"
        if attitude == "冷漠":
            return f"{pronoun}看你的眼神冷淡而戒备。"
        return f"{pronoun}看你的眼神里带着陌生与戒备。"

    @staticmethod
    def _pronoun(gender: str) -> str:
        return "她" if gender == "女" else "他" if gender == "男" else "对方"

    @classmethod
    def _appearance_line(cls, appearance: dict[str, str]) -> str:
        """把可直接观察的形貌字段拼成一句自然语言；全缺时返回空串。"""
        gender = appearance.get("gender", "")
        pronoun = cls._pronoun(gender)
        parts: list[str] = []
        if gender:
            parts.append(f"{pronoun}看起来是位{gender}子")
        attire = appearance.get("attire", "")
        if attire:
            parts.append(f"穿着{attire}")
        features = appearance.get("features", "")
        if features:
            parts.append(features)
        if not parts:
            return ""
        return "，".join(parts[:2]) + ("；" + parts[2] if len(parts) > 2 else "") + "。"
