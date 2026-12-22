"""内容配置加载：NPC、地图、物品、任务、商店、境界等静态内容均来自 content/*.json。

约定（docs/项目整体排期表.md M3-07）：
- 内容与代码解耦，调整内容只需改 JSON 并重启；
- 加载时做必填/类型/引用完整性校验，校验失败抛 ContentConfigError，启动即失败；
- 本模块不依赖任何业务服务，只做配置读取与校验。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.modules.xiuxian.services.event_registry import EVENT_REGISTRY

CONTENT_DIR = Path(__file__).resolve().parent.parent / "content"


class ContentConfigError(RuntimeError):
    """内容配置缺失或格式非法；服务启动时应立即失败并指出字段。"""


def _read_json(file_name: str) -> Any:
    path = CONTENT_DIR / file_name
    if not path.exists():
        raise ContentConfigError(f"缺少内容配置：{path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ContentConfigError(
            f"内容配置 JSON 解析失败：{file_name} 第 {error.lineno} 行 {error.msg}"
        ) from error


def _require_list(file_name: str, payload: Any) -> list[dict]:
    if not isinstance(payload, list):
        raise ContentConfigError(f"内容配置应为数组：{file_name}")
    for index, entry in enumerate(payload):
        if not isinstance(entry, dict):
            raise ContentConfigError(f"内容配置第 {index} 项应为对象：{file_name}")
    return payload


def _require_str(entry: dict, field: str, file_name: str, index: int) -> str:
    value = entry.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ContentConfigError(
            f"内容配置 {file_name} 第 {index} 项缺少字符串字段 {field}"
        )
    return value


def load_items() -> list[dict]:
    """加载并校验物品配置：id/name/kind 必填，effect 必须为对象。"""
    entries = _require_list("items.json", _read_json("items.json"))
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        item_id = _require_str(entry, "id", "items.json", index)
        _require_str(entry, "name", "items.json", index)
        _require_str(entry, "kind", "items.json", index)
        effect = entry.get("effect", {})
        if not isinstance(effect, dict):
            raise ContentConfigError(
                f"内容配置 items.json 第 {index} 项 effect 应为对象"
            )
        if item_id in seen:
            raise ContentConfigError(f"内容配置 items.json 物品 id 重复：{item_id}")
        seen.add(item_id)
    return entries


def _require_int(
    entry: dict, field: str, file_name: str, index: int, minimum: int = 0
) -> int:
    value = entry.get(field)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ContentConfigError(
            f"内容配置 {file_name} 第 {index} 项字段 {field} 应为不小于 {minimum} 的整数"
        )
    return value


def load_shops() -> list[dict]:
    """加载并校验商店配置：npc_id/name/stock 必填，引用物品必须存在。"""
    item_ids = {entry["id"] for entry in load_items()}
    entries = _require_list("shops.json", _read_json("shops.json"))
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        npc_id = _require_str(entry, "npc_id", "shops.json", index)
        _require_str(entry, "name", "shops.json", index)
        stock = entry.get("stock")
        if not isinstance(stock, list) or not stock:
            raise ContentConfigError(
                f"内容配置 shops.json 第 {index} 项 stock 应为非空数组"
            )
        for stock_index, row in enumerate(stock):
            if not isinstance(row, dict):
                raise ContentConfigError(
                    f"内容配置 shops.json {npc_id} 第 {stock_index} 项应为对象"
                )
            item_id = _require_str(row, "item_id", "shops.json", index)
            if item_id not in item_ids:
                raise ContentConfigError(
                    f"内容配置 shops.json 引用了未定义物品：{item_id}"
                )
            _require_int(row, "price", "shops.json", index, minimum=1)
            _require_int(row, "stock", "shops.json", index, minimum=0)
        if npc_id in seen:
            raise ContentConfigError(
                f"内容配置 shops.json 商店 npc_id 重复：{npc_id}"
            )
        seen.add(npc_id)
    return entries


def load_quests() -> list[dict]:
    """加载并校验任务配置：目标事件必须已登记，奖励引用的物品必须存在，前置任务必须存在。"""
    item_ids = {entry["id"] for entry in load_items()}
    entries = _require_list("quests.json", _read_json("quests.json"))
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        quest_id = _require_str(entry, "id", "quests.json", index)
        _require_str(entry, "name", "quests.json", index)
        _require_str(entry, "giver_npc_id", "quests.json", index)
        if quest_id in seen:
            raise ContentConfigError(f"内容配置 quests.json 任务 id 重复：{quest_id}")
        seen.add(quest_id)

        objective = entry.get("objective")
        if not isinstance(objective, dict):
            raise ContentConfigError(
                f"内容配置 quests.json {quest_id} 缺少 objective 对象"
            )
        event_type = _require_str(objective, "event_type", "quests.json", index)
        if event_type not in EVENT_REGISTRY:
            raise ContentConfigError(
                f"内容配置 quests.json {quest_id} 引用了未登记事件：{event_type}"
            )
        _require_int(objective, "count", "quests.json", index, minimum=1)
        for filter_key in ("npc_id", "item_id", "direction"):
            value = objective.get(filter_key)
            if value is not None and not isinstance(value, str):
                raise ContentConfigError(
                    f"内容配置 quests.json {quest_id} 的 objective.{filter_key} 应为字符串"
                )

        rewards = entry.get("rewards", {})
        if not isinstance(rewards, dict):
            raise ContentConfigError(
                f"内容配置 quests.json {quest_id} 的 rewards 应为对象"
            )
        stones = rewards.get("spirit_stones", 0)
        if not isinstance(stones, int) or isinstance(stones, bool) or stones < 0:
            raise ContentConfigError(
                f"内容配置 quests.json {quest_id} 的 rewards.spirit_stones 应为非负整数"
            )
        reward_items = rewards.get("items", [])
        if not isinstance(reward_items, list):
            raise ContentConfigError(
                f"内容配置 quests.json {quest_id} 的 rewards.items 应为数组"
            )
        for row in reward_items:
            if not isinstance(row, dict):
                raise ContentConfigError(
                    f"内容配置 quests.json {quest_id} 的奖励物品应为对象"
                )
            reward_item_id = _require_str(row, "item_id", "quests.json", index)
            if reward_item_id not in item_ids:
                raise ContentConfigError(
                    f"内容配置 quests.json {quest_id} 奖励引用了未定义物品：{reward_item_id}"
                )
            _require_int(row, "quantity", "quests.json", index, minimum=1)
        relation = rewards.get("relation")
        if relation is not None:
            if not isinstance(relation, dict):
                raise ContentConfigError(
                    f"内容配置 quests.json {quest_id} 的 rewards.relation 应为对象"
                )
            _require_str(relation, "npc_id", "quests.json", index)
            delta = relation.get("delta")
            if not isinstance(delta, int) or isinstance(delta, bool):
                raise ContentConfigError(
                    f"内容配置 quests.json {quest_id} 的 rewards.relation.delta 应为整数"
                )

        limit = entry.get("time_limit_ticks", 0)
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
            raise ContentConfigError(
                f"内容配置 quests.json {quest_id} 的 time_limit_ticks 应为非负整数"
            )

    for entry in entries:
        prerequisite = entry.get("prerequisite_quest_id")
        if prerequisite is not None and prerequisite not in seen:
            raise ContentConfigError(
                f"内容配置 quests.json {entry['id']} 的前置任务不存在：{prerequisite}"
            )
    return entries
