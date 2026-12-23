"""对话记忆服务：按（玩家, NPC）组装上下文并裁剪，保证叙事连贯且不无限膨胀。

规则（docs/项目整体排期表.md M3-03）：
- 只取最近 MEMORY_MAX_TURNS 轮对话；
- 上下文总长度裁剪到 MEMORY_MAX_CHARS 以内，超出时从最旧一轮开始丢弃；
- 记忆按玩家隔离：`npcs.last_dialogue` 以 player_id 为键存摘要，A 玩家的上下文不会串给 B。
"""

from __future__ import annotations

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository

MEMORY_MAX_TURNS = 8
MEMORY_MAX_CHARS = 1200
SUMMARY_MAX_CHARS = 60


def trim_lines(lines: list[str], max_chars: int = MEMORY_MAX_CHARS) -> list[str]:
    """保留尽量新的上下文行，使总长度不超过 max_chars（至少保留最后一行）。"""
    kept: list[str] = []
    total = 0
    for line in reversed(lines):
        if kept and total + len(line) > max_chars:
            break
        kept.append(line)
        total += len(line)
    return list(reversed(kept))


def build_memory_lines(
    repository: XiuxianRepository,
    player_id: str,
    npc_id: str,
    npc_name: str,
    max_turns: int = MEMORY_MAX_TURNS,
    max_chars: int = MEMORY_MAX_CHARS,
) -> list[str]:
    """读取最近对话并转为叙事器可用的上下文行。"""
    recent = repository.list_dialogues(player_id, npc_id, limit=max_turns)
    lines = [
        f"玩家：{item.player_msg}\n{npc_name}：{item.npc_reply}" for item in recent
    ]
    return trim_lines(lines, max_chars=max_chars)


def summarize_turn(message: str, reply: str) -> str:
    """把一轮对话压缩成一句摘要，供 NPC 侧跨玩家记忆使用。"""
    text = f"玩家「{message.strip()}」→「{reply.strip()}」"
    return text[:SUMMARY_MAX_CHARS]


def merge_memory_summary(
    last_dialogue: dict[str, str], player_id: str, summary: str
) -> dict[str, str]:
    """写入指定玩家的记忆摘要；顺带清理 MVP 期的单键格式（player/npc）。"""
    memory = {
        key: value
        for key, value in (last_dialogue or {}).items()
        if key not in ("player", "npc")
    }
    memory[player_id] = summary
    return memory
