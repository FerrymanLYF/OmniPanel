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
