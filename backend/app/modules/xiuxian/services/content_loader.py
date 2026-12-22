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
