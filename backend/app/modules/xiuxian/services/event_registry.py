"""世界事件注册表：所有可写入的事件类型必须先在登记表登记。

约束（docs/项目整体排期表.md M3-02）：
- 未登记的事件类型一律拒绝写入，避免脏数据污染事件流与回放；
- 每条登记声明版本、说明与可见范围（public 世界共享 / private 玩家私有），供 M5 可见性过滤复用；
- 每项版本号在语义变更时递增，事件 payload 变更必须同步升版本。
"""

from __future__ import annotations

from typing import Any

# type -> {version, description, scope}
EVENT_REGISTRY: dict[str, dict[str, Any]] = {
    "npc_move": {
        "version": 1,
        "description": "NPC 按 current_goal 移动一步",
        "scope": "public",
    },
    "npc_idle": {
        "version": 1,
        "description": "NPC 本轮未能移动，原地停留",
        "scope": "public",
    },
    "player_move": {
        "version": 1,
        "description": "玩家网格移动成功",
        "scope": "private",
    },
    "talk": {
        "version": 1,
        "description": "玩家与 NPC 完成一次对话，含关系变化",
        "scope": "private",
    },
    "worry_change": {
        "version": 1,
        "description": "NPC 挂念因玩家介入或世界节拍发生变化",
        "scope": "public",
    },
    "inventory_gain": {
        "version": 1,
        "description": "玩家获得物品",
        "scope": "private",
    },
    "inventory_use": {
        "version": 1,
        "description": "玩家使用物品并结算效果",
        "scope": "private",
    },
    "inventory_drop": {
        "version": 1,
        "description": "玩家丢弃物品",
        "scope": "private",
    },
    "trade": {
        "version": 1,
        "description": "买卖或赠送交易完成",
        "scope": "private",
    },
    "quest_accept": {
        "version": 1,
        "description": "玩家接取任务",
        "scope": "private",
    },
    "quest_progress": {
        "version": 1,
        "description": "任务进度推进",
        "scope": "private",
    },
    "quest_complete": {
        "version": 1,
        "description": "任务完成并发放奖励",
        "scope": "private",
    },
    "quest_fail": {
        "version": 1,
        "description": "任务失败",
        "scope": "private",
    },
    "events_pruned": {
        "version": 1,
        "description": "事件表按保留策略清理",
        "scope": "public",
    },
    "cultivate": {
        "version": 1,
        "description": "玩家修炼并获得修为",
        "scope": "private",
    },
    "breakthrough": {
        "version": 1,
        "description": "突破成功并提升境界",
        "scope": "private",
    },
    "breakthrough_fail": {
        "version": 1,
        "description": "突破失败并扣除修为",
        "scope": "private",
    },
    "golden_finger": {
        "version": 1,
        "description": "突破成功时觉醒金手指",
        "scope": "private",
    },
    "combat_start": {
        "version": 1,
        "description": "战斗开始",
        "scope": "private",
    },
    "combat_end": {
        "version": 1,
        "description": "战斗结束（胜/负/脱身）",
        "scope": "private",
    },
    "npc_death": {
        "version": 1,
        "description": "NPC 死亡并记录击杀来源",
        "scope": "public",
    },
    "player_death": {
        "version": 1,
        "description": "玩家身死",
        "scope": "private",
    },
    "possession_enter": {
        "version": 1,
        "description": "魂穿进入死亡躯体（接管）",
        "scope": "private",
    },
    "possession_advance": {
        "version": 1,
        "description": "魂穿状态推进（接管→代管→残魂）",
        "scope": "private",
    },
    "possession_end": {
        "version": 1,
        "description": "魂穿结束并回归原生状态",
        "scope": "private",
    },
    "story_action": {
        "version": 1,
        "description": "V3 剧情规则行动与结算摘要",
        "scope": "private",
    },
    "zhaotu_escalate": {
        "version": 1,
        "description": "赵屠讨债阶段升级或离线占屋",
        "scope": "public",
    },
    "zhaotu_warning": {
        "version": 1,
        "description": "赵屠耐心即将耗尽的提前警告",
        "scope": "public",
    },
    "suwan_state": {
        "version": 1,
        "description": "苏晚变量或计划发生变化",
        "scope": "public",
    },
    "suwan_strike": {
        "version": 1,
        "description": "苏晚假意顺从或下毒行刺结果",
        "scope": "public",
    },
    "shibo_stance": {
        "version": 1,
        "description": "石伯立场变化/作证/报信",
        "scope": "public",
    },
    "face_slap": {
        "version": 1,
        "description": "V3 分层打脸事件（tier 1/2/3）与见证者乘数",
        "scope": "public",
    },
    "thug_event": {
        "version": 1,
        "description": "赵大赵二被收买/挑拨等程序层事件",
        "scope": "public",
    },
    "soul_echo": {
        "version": 1,
        "description": "残魂协作记忆闪回与同步提升",
        "scope": "private",
    },
    "soul_backlash": {
        "version": 1,
        "description": "残魂反扑：强制台词、扣血与警觉",
        "scope": "private",
    },
    "story_ending": {
        "version": 1,
        "description": "V3 剧情结局达成",
        "scope": "private",
    },
}


class UnknownEventTypeError(ValueError):
    """未登记的事件类型。"""


def ensure_registered(event_type: str) -> None:
    if event_type not in EVENT_REGISTRY:
        raise UnknownEventTypeError(
            f"未登记的事件类型：{event_type}（请先在 event_registry 登记）"
        )


def is_public(event_type: str) -> bool:
    entry = EVENT_REGISTRY.get(event_type)
    return bool(entry and entry["scope"] == "public")


def registry_snapshot() -> list[dict[str, Any]]:
    """返回事件注册表快照，供文档与验收核对。"""
    return [
        {
            "type": event_type,
            "version": entry["version"],
            "description": entry["description"],
            "scope": entry["scope"],
        }
        for event_type, entry in sorted(EVENT_REGISTRY.items())
    ]
