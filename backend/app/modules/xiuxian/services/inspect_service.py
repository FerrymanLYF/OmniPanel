"""观察服务：按规则把 NPC 的权威状态整理成结构化信息（只读，不调用 LLM）。

边界：
- 信息全部来自数据库与内容配置，禁止编造未登记的设定；
- 文案由确定性模板拼接，后续如需润色只能替换表达，不得改动事实字段。
"""

from __future__ import annotations

from app.modules.xiuxian.dto.xiuxian_dto import InspectDTO
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.death_service import DeathService
from app.modules.xiuxian.services.llm_narrator import attitude_label

PROFILE_FACT_KEYS = ("age", "origin", "background")
APPEARANCE_KEYS = ("gender", "attire", "features")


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
        unlocked_texts: list[str] = []
        if self.story_service is not None:
            worry = self.story_service.main_worry(npc_id)
            secondary_worry = self.story_service.secondary_worry(npc_id)
            story_hints = self.story_service.inspect_hints(player_id, npc_id)
            unlocked_texts = self.story_service.note_observe(player_id, npc_id)

        lines = [f"{npc.name}，{npc.role}，{realm}，{status_label}。"]
        appearance_line = self._appearance_line(appearance)
        if appearance_line:
            lines.append(appearance_line)
        if npc.current_goal:
            lines.append(f"此刻正在{npc.current_goal}。")
        if worry:
            lines.append(f"心事：{worry['title']}。{worry['hint']}")
        if secondary_worry:
            lines.append(f"挂念：{secondary_worry['title']}。{secondary_worry['hint']}")
        for hint in story_hints:
            lines.append(hint)
        for text in unlocked_texts:
            lines.append(text)
        facts = [
            str(profile[key]).strip()
            for key in PROFILE_FACT_KEYS
            if str(profile.get(key, "")).strip()
        ]
        if facts:
            lines.append("听说：" + "，".join(facts) + "。")
        lines.append(f"对你的态度：{attitude}（{relation.value}）。")
        lines.append(possession_note)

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
            lines=lines,
        )

    @staticmethod
    def _appearance_line(appearance: dict[str, str]) -> str:
        """把可直接观察的形貌字段拼成一句自然语言；全缺时返回空串。"""
        gender = appearance.get("gender", "")
        pronoun = "她" if gender == "女" else "他" if gender == "男" else "对方"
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
