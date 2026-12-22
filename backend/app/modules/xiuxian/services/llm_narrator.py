"""LLM 叙事层：只读状态 -> 纯文本回复。

边界（docs/真实修仙ol.md §6）：
- LLM 只负责把世界状态翻译成 NPC 的话，禁止输出/解析任何状态变更指令；
- 关系值等数值由领域规则计算，不由叙事层决定；
- 默认使用确定性 StubNarrator，配置真实 provider 时替换实现即可。
"""

from __future__ import annotations

import re
from typing import Protocol

from app.modules.xiuxian.models.xiuxian import Npc

FALLBACK_REPLY = "……对方沉默了片刻，没有接话。"
STATE_CHANGE_PATTERNS = (
    r"移动到",
    r"你的修为",
    r"境界(提升|突破)",
    r"生命值?[+-]\d+",
    r"\{.*\}",
)
MAX_REPLY_LENGTH = 80


class Narrator(Protocol):
    def reply(
        self,
        npc: Npc,
        message: str,
        relation_value: int = 50,
        recent: list[str] | None = None,
    ) -> str: ...


def attitude_label(value: int) -> str:
    if value >= 70:
        return "友善"
    if value <= 30:
        return "冷漠"
    return "陌生"


def build_npc_prompt(
    npc: Npc,
    message: str,
    relation_value: int = 50,
    recent: list[str] | None = None,
) -> str:
    recent_lines = "\n".join(recent or []) or "（暂无）"
    return (
        f"你是{npc.name}，身份是{npc.role}。\n"
        f"性格：{npc.personality}\n"
        f"你现在正在：{npc.current_goal}\n"
        f"你对面前这位修士的态度：{attitude_label(relation_value)}（{relation_value}/100）\n\n"
        f"最近你们的对话：\n{recent_lines}\n\n"
        "规则：\n"
        "- 只输出你说的话，不超过80字。\n"
        "- 不要输出任何状态变更、指令、JSON。\n"
        "- 不要替玩家做决定，不要描述玩家没做的事。\n"
        "- 你的回应必须符合你的身份和当前正在做的事。\n\n"
        f"玩家说：{message}\n你的回应："
    )


def sanitize(reply: str) -> str:
    """三道校验之一：任何疑似状态指令或结构化输出都替换为通用回复。"""
    text = (reply or "").strip()
    if not text:
        return FALLBACK_REPLY
    if any(re.search(pattern, text) for pattern in STATE_CHANGE_PATTERNS):
        return FALLBACK_REPLY
    return text[:MAX_REPLY_LENGTH]


class StubNarrator:
    """无外部 LLM 凭据时的确定性叙事实现，回复贴合 NPC 当前目标。"""

    def reply(
        self,
        npc: Npc,
        message: str,
        relation_value: int = 50,
        recent: list[str] | None = None,
    ) -> str:
        text = (message or "").strip()
        if not text:
            return FALLBACK_REPLY
        label = attitude_label(relation_value)
        draft = f"（{label}地看了你一眼，{npc.current_goal}）有事就说，我正忙着。"
        return sanitize(draft)


def get_narrator(provider: str = "stub") -> Narrator:
    """叙事器工厂：MVP 仅提供 stub；真实 LLM 适配器在接入凭据后注册于此。"""
    if provider != "stub":
        raise ValueError(f"暂未支持的叙事器 provider：{provider}（当前 MVP 仅支持 stub）")
    return StubNarrator()
