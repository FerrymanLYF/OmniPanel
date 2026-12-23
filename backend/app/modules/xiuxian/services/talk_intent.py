"""对话意图规则：把玩家消息映射为确定性的「递物品」意图（不调用 LLM）。

边界（docs/真实修仙ol.md §6）：
- 是否生效、扣不扣物品、加多少关系全部由规则层决定，LLM 不参与；
- 问句不触发（例如「你需要灵草吗？」只是询问，不算递出）；
- 未命中一律按普通对话处理。
"""

from __future__ import annotations

from dataclasses import dataclass

QUESTION_MARKERS = (
    "?",
    "？",
    "吗",
    "呢",
    "能不能",
    "可以吗",
    "要不要",
    "干嘛",
    "干什么",
    "做什么",
    "为什么",
    "怎么",
    "什么",
)

ITEM_ALIASES: tuple[tuple[str, str], ...] = (
    ("灵草", "item_spirit_herb"),
    ("回气丹", "item_heal_pill"),
    ("青玉牌", "item_jade_token"),
)

GIVE_VERBS = ("递给", "交给", "送给你", "送你", "给你", "拿去", "收下")
OTHER_NPC_NAMES = ("柳娘", "青禾", "石伯")
CURRENT_NPC_NAMES = {"npc_liuniang": "柳娘", "npc_qinghe": "青禾", "npc_shibo": "石伯"}


@dataclass(frozen=True)
class GiveItemIntent:
    item_id: str
    item_name: str


def is_question(text: str) -> bool:
    return any(marker in text for marker in QUESTION_MARKERS)


def match_give_item(npc_id: str, message: str) -> GiveItemIntent | None:
    """识别「把某物递给某 NPC」的赠予意图；问句或提到其他 NPC 时不触发。"""
    text = (message or "").strip()
    if not text or is_question(text):
        return None
    if not any(verb in text for verb in GIVE_VERBS) and "把" not in text:
        return None

    current_name = CURRENT_NPC_NAMES.get(npc_id, "")
    for other_name in OTHER_NPC_NAMES:
        if other_name != current_name and other_name in text:
            return None

    for alias, item_id in ITEM_ALIASES:
        if alias in text:
            return GiveItemIntent(item_id=item_id, item_name=alias)
    return None
