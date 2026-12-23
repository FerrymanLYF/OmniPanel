"""对话意图规则：把玩家消息映射为少量确定性动作标签（不调用 LLM）。

边界（docs/真实修仙ol.md §6）：
- 是否生效、加多少进度与关系值全部由代码规则决定，LLM 不参与；
- 问句不触发（例如「你需要我帮你干嘛？」只是询问，不算应下）；
- 只登记明确可结算的动作，未命中一律按普通对话处理。
"""

from __future__ import annotations

from dataclasses import dataclass

QUESTION_MARKERS = (
    "?",
    "？",
    "吗",
    "呢",
    "干嘛",
    "干什么",
    "做什么",
    "为什么",
    "怎么",
    "啥",
    "需要我",
)


@dataclass(frozen=True)
class TalkIntent:
    id: str
    npc_id: str
    quest_id: str
    label: str
    keywords: tuple[str, ...]
    relation_bonus: int = 2


TALK_INTENTS: tuple[TalkIntent, ...] = (
    TalkIntent(
        id="help_liuniang_weigh_herbs",
        npc_id="npc_liuniang",
        quest_id="quest_weigh_herbs",
        label="帮柳娘称药",
        keywords=(
            "称药",
            "称一称",
            "过秤",
            "递黄芪",
            "递筐",
            "记斤两",
            "帮你称",
            "帮你递",
            "帮你干",
            "帮你干活",
            "搭把手",
            "这就干",
            "这就去",
            "好嘞",
            "我来帮",
            "我来干",
            "我来称",
            "交给我",
        ),
        relation_bonus=2,
    ),
)


def is_question(text: str) -> bool:
    return any(marker in text for marker in QUESTION_MARKERS)


def match_talk_intent(npc_id: str, message: str) -> TalkIntent | None:
    """按 NPC 与关键词匹配对话意图；问句或未命中返回 None。"""
    text = (message or "").strip()
    if not text or is_question(text):
        return None
    for intent in TALK_INTENTS:
        if intent.npc_id != npc_id:
            continue
        if any(keyword in text for keyword in intent.keywords):
            return intent
    return None
