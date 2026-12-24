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
    """加载并校验商店配置：npc_id/name/stock 必填，引用 NPC 与物品必须存在。"""
    item_ids = {entry["id"] for entry in load_items()}
    npc_ids = {entry["id"] for entry in load_npcs()}
    entries = _require_list("shops.json", _read_json("shops.json"))
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        npc_id = _require_str(entry, "npc_id", "shops.json", index)
        _require_str(entry, "name", "shops.json", index)
        if npc_id not in npc_ids:
            raise ContentConfigError(
                f"内容配置 shops.json 引用了未定义 NPC：{npc_id}"
            )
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


def load_map() -> dict:
    """加载并校验地图配置：width/height 正整数，阻挡格必须在界内且不重复。"""
    payload = _read_json("map.json")
    if not isinstance(payload, dict):
        raise ContentConfigError("内容配置 map.json 应为对象")
    width = _require_int(payload, "width", "map.json", 0, minimum=2)
    height = _require_int(payload, "height", "map.json", 0, minimum=2)
    blocked = payload.get("blocked", [])
    if not isinstance(blocked, list):
        raise ContentConfigError("内容配置 map.json 的 blocked 应为数组")
    seen: set[tuple[int, int]] = set()
    for index, cell in enumerate(blocked):
        if not isinstance(cell, dict):
            raise ContentConfigError(
                f"内容配置 map.json 阻挡格第 {index} 项应为对象"
            )
        x = _require_int(cell, "x", "map.json", index, minimum=0)
        y = _require_int(cell, "y", "map.json", index, minimum=0)
        if x >= width or y >= height:
            raise ContentConfigError(
                f"内容配置 map.json 阻挡格越界：({x},{y}) 超出 {width}×{height}"
            )
        if (x, y) in seen:
            raise ContentConfigError(f"内容配置 map.json 阻挡格重复：({x},{y})")
        seen.add((x, y))
    return {"width": width, "height": height, "blocked": blocked}


def load_realms() -> list[dict]:
    """加载并校验境界配置：order 从 1 连续递增，修为阈值不递减。"""
    entries = _require_list("realms.json", _read_json("realms.json"))
    seen_ids: set[str] = set()
    seen_orders: set[int] = set()
    previous_required = -1
    for index, entry in enumerate(entries):
        realm_id = _require_str(entry, "id", "realms.json", index)
        _require_str(entry, "name", "realms.json", index)
        order = _require_int(entry, "order", "realms.json", index, minimum=1)
        required = _require_int(
            entry, "cultivation_required", "realms.json", index, minimum=0
        )
        if realm_id in seen_ids:
            raise ContentConfigError(f"内容配置 realms.json 境界 id 重复：{realm_id}")
        if order in seen_orders:
            raise ContentConfigError(f"内容配置 realms.json 境界 order 重复：{order}")
        if required < previous_required:
            raise ContentConfigError(
                f"内容配置 realms.json 境界修为阈值应单调不减：{realm_id}"
            )
        seen_ids.add(realm_id)
        seen_orders.add(order)
        previous_required = required
    ordered = sorted(entry["order"] for entry in entries)
    if ordered != list(range(1, len(entries) + 1)):
        raise ContentConfigError("内容配置 realms.json 的 order 必须从 1 连续递增")
    return sorted(entries, key=lambda entry: entry["order"])


def load_npcs() -> list[dict]:
    """加载并校验 NPC 种子：id 唯一，坐标在界内且不落在阻挡格上。"""
    map_config = load_map()
    width, height = map_config["width"], map_config["height"]
    blocked = {(cell["x"], cell["y"]) for cell in map_config["blocked"]}
    entries = _require_list("npcs.json", _read_json("npcs.json"))
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        npc_id = _require_str(entry, "id", "npcs.json", index)
        _require_str(entry, "name", "npcs.json", index)
        _require_str(entry, "role", "npcs.json", index)
        _require_str(entry, "current_goal", "npcs.json", index)
        _require_str(entry, "personality", "npcs.json", index)
        x = _require_int(entry, "x", "npcs.json", index, minimum=0)
        y = _require_int(entry, "y", "npcs.json", index, minimum=0)
        if x >= width or y >= height:
            raise ContentConfigError(
                f"内容配置 npcs.json {npc_id} 坐标越界：({x},{y})"
            )
        if (x, y) in blocked:
            raise ContentConfigError(
                f"内容配置 npcs.json {npc_id} 落在阻挡格：({x},{y})"
            )
        if npc_id in seen:
            raise ContentConfigError(f"内容配置 npcs.json NPC id 重复：{npc_id}")
        seen.add(npc_id)

        max_hp = entry.get("max_hp")
        hp = entry.get("hp")
        for field in ("hp", "max_hp", "attack", "defense"):
            if field in entry:
                _require_int(entry, field, "npcs.json", index, minimum=0)
        if max_hp is not None and hp is not None and hp > max_hp:
            raise ContentConfigError(
                f"内容配置 npcs.json {npc_id} 的 hp 不得大于 max_hp"
            )
        if "realm" in entry and (
            not isinstance(entry["realm"], str) or not entry["realm"].strip()
        ):
            raise ContentConfigError(
                f"内容配置 npcs.json {npc_id} 的 realm 应为非空字符串"
            )
        if "profile" in entry:
            profile = entry["profile"]
            if not isinstance(profile, dict) or any(
                not isinstance(key, str) or not isinstance(value, str)
                for key, value in profile.items()
            ):
                raise ContentConfigError(
                    f"内容配置 npcs.json {npc_id} 的 profile 应为字符串字典"
                )
        if "loadout" in entry:
            _validate_npc_loadout(entry["loadout"], npc_id)
    return entries


NPC_LOADOUT_SLOTS = {"upper", "lower", "shoes", "hand", "carry"}


def _validate_npc_loadout(loadout: Any, npc_id: str) -> None:
    """校验 NPC 身上物品配置：五槽位、条目字段、隐藏物 requires 必须指向已定义事实。"""
    if not isinstance(loadout, dict):
        raise ContentConfigError(f"内容配置 npcs.json {npc_id} 的 loadout 应为对象")
    unknown_slots = set(loadout) - NPC_LOADOUT_SLOTS
    if unknown_slots:
        raise ContentConfigError(
            f"内容配置 npcs.json {npc_id} 的 loadout 含未知槽位：{sorted(unknown_slots)}"
        )
    fact_keys: set[str] | None = None
    seen_item_keys: set[str] = set()
    for slot, entries in loadout.items():
        if not isinstance(entries, list):
            raise ContentConfigError(
                f"内容配置 npcs.json {npc_id} 的 loadout.{slot} 应为数组"
            )
        for index, item in enumerate(entries):
            if not isinstance(item, dict):
                raise ContentConfigError(
                    f"内容配置 npcs.json {npc_id} 的 loadout.{slot} 第 {index} 项应为对象"
                )
            item_key = _require_str(item, "key", f"npcs.json {npc_id}.{slot}", index)
            _require_str(item, "name", f"npcs.json {npc_id}.{slot}", index)
            if item_key in seen_item_keys:
                raise ContentConfigError(
                    f"内容配置 npcs.json {npc_id} 的 loadout 物品 key 重复：{item_key}"
                )
            seen_item_keys.add(item_key)
            tier = item.get("tier", "open")
            if tier not in ("open", "concealed"):
                raise ContentConfigError(
                    f"内容配置 npcs.json {npc_id} 的 loadout.{slot}.{item_key} tier 仅支持 open/concealed"
                )
            if tier == "concealed":
                requires = item.get("requires")
                if not isinstance(requires, str) or not requires.strip():
                    raise ContentConfigError(
                        f"内容配置 npcs.json {npc_id} 的隐藏物 {item_key} 缺少 requires"
                    )
                if fact_keys is None:
                    fact_keys = {fact["key"] for fact in load_story()["facts"]}
                if requires not in fact_keys:
                    raise ContentConfigError(
                        f"内容配置 npcs.json {npc_id} 的隐藏物 {item_key} 引用了未定义事实：{requires}"
                    )
            for field in ("desc", "probe_line"):
                if field in item and not isinstance(item[field], str):
                    raise ContentConfigError(
                        f"内容配置 npcs.json {npc_id} 的 loadout.{slot}.{item_key} 的 {field} 应为字符串"
                    )


def load_player() -> dict:
    """加载并校验默认玩家种子：坐标合法，境界必须在 realms.json 中定义。"""
    map_config = load_map()
    width, height = map_config["width"], map_config["height"]
    blocked = {(cell["x"], cell["y"]) for cell in map_config["blocked"]}
    payload = _read_json("player.json")
    if not isinstance(payload, dict):
        raise ContentConfigError("内容配置 player.json 应为对象")
    player_id = _require_str(payload, "id", "player.json", 0)
    _require_str(payload, "name", "player.json", 0)
    x = _require_int(payload, "x", "player.json", 0, minimum=0)
    y = _require_int(payload, "y", "player.json", 0, minimum=0)
    if x >= width or y >= height:
        raise ContentConfigError(f"内容配置 player.json 坐标越界：({x},{y})")
    if (x, y) in blocked:
        raise ContentConfigError(f"内容配置 player.json 出生点落在阻挡格：({x},{y})")

    realm_names = {entry["name"] for entry in load_realms()}
    realm = _require_str(payload, "realm", "player.json", 0)
    if realm not in realm_names:
        raise ContentConfigError(
            f"内容配置 player.json 境界未在 realms.json 定义：{realm}"
        )
    stats = payload.get("stats", {})
    if not isinstance(stats, dict) or not all(
        isinstance(value, int) and not isinstance(value, bool)
        for value in stats.values()
    ):
        raise ContentConfigError("内容配置 player.json 的 stats 应为整数对象")
    for field in ("hp", "max_hp", "spirit_stones"):
        if field in payload:
            _require_int(payload, field, "player.json", 0, minimum=0)
    if player_id is None:  # pragma: no cover - _require_str 已保证非空
        raise ContentConfigError("内容配置 player.json 缺少 id")
    return payload


def load_cultivation() -> dict:
    """加载并校验修炼配置：每日上限、收益系数、突破概率与金手指池。"""
    payload = _read_json("cultivation.json")
    if not isinstance(payload, dict):
        raise ContentConfigError("内容配置 cultivation.json 应为对象")
    config = {
        "daily_cap": _require_int(payload, "daily_cap", "cultivation.json", 0, minimum=1),
        "base_gain": _require_int(payload, "base_gain", "cultivation.json", 0, minimum=1),
        "spirit_divisor": _require_int(
            payload, "spirit_divisor", "cultivation.json", 0, minimum=1
        ),
        "realm_bonus": _require_int(
            payload, "realm_bonus", "cultivation.json", 0, minimum=0
        ),
        "breakthrough_base_chance": _require_int(
            payload, "breakthrough_base_chance", "cultivation.json", 0, minimum=1
        ),
        "breakthrough_luck_divisor": _require_int(
            payload, "breakthrough_luck_divisor", "cultivation.json", 0, minimum=1
        ),
        "breakthrough_fail_penalty_ratio": _require_int(
            payload, "breakthrough_fail_penalty_ratio", "cultivation.json", 0, minimum=0
        ),
        "golden_finger_chance": _require_int(
            payload, "golden_finger_chance", "cultivation.json", 0, minimum=0
        ),
    }
    if config["breakthrough_base_chance"] > 100:
        raise ContentConfigError("内容配置 cultivation.json 突破基础概率不得超过 100")
    if config["golden_finger_chance"] > 100:
        raise ContentConfigError("内容配置 cultivation.json 金手指概率不得超过 100")
    fingers = payload.get("golden_fingers", [])
    if not isinstance(fingers, list) or not fingers:
        raise ContentConfigError(
            "内容配置 cultivation.json 的 golden_fingers 应为非空数组"
        )
    for finger in fingers:
        if not isinstance(finger, str) or not finger.strip():
            raise ContentConfigError(
                "内容配置 cultivation.json 的 golden_fingers 每项应为非空字符串"
            )
    config["golden_fingers"] = fingers
    return config


def load_death() -> dict:
    """加载并校验死亡规则配置：世界日长度与夺舍池有效天数。"""
    payload = _read_json("death.json")
    if not isinstance(payload, dict):
        raise ContentConfigError("内容配置 death.json 应为对象")
    return {
        "world_day_ticks": _require_int(
            payload, "world_day_ticks", "death.json", 0, minimum=1
        ),
        "pool_days": _require_int(payload, "pool_days", "death.json", 0, minimum=1),
    }


def load_possession() -> dict:
    """加载并校验魂穿配置：短锁节拍与旧识怀疑阈值。"""
    payload = _read_json("possession.json")
    if not isinstance(payload, dict):
        raise ContentConfigError("内容配置 possession.json 应为对象")
    config = {
        "lock_ticks": _require_int(
            payload, "lock_ticks", "possession.json", 0, minimum=1
        ),
        "suspicion_base_threshold": _require_int(
            payload, "suspicion_base_threshold", "possession.json", 0, minimum=1
        ),
        "suspicion_luck_divisor": _require_int(
            payload, "suspicion_luck_divisor", "possession.json", 0, minimum=1
        ),
    }
    if config["suspicion_base_threshold"] > 100:
        raise ContentConfigError("内容配置 possession.json 怀疑阈值不得超过 100")
    return config


def _require_number(
    payload: dict, field: str, filename: str, index: int, minimum: float = 0.0
) -> float:
    value = payload.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContentConfigError(f"内容配置 {filename} 第 {index} 项 {field} 应为数字")
    if value < minimum:
        raise ContentConfigError(
            f"内容配置 {filename} 第 {index} 项 {field} 不得小于 {minimum}"
        )
    return float(value)


def _validate_worry_template(
    node: dict, index: int, npc_ids: set[str], item_ids: set[str]
) -> tuple[str, str]:
    if not isinstance(node, dict):
        raise ContentConfigError(f"内容配置 worries.json 第 {index} 条挂念应为对象")
    npc_id = _require_str(node, "npc_id", "worries.json", index)
    if npc_id not in npc_ids:
        raise ContentConfigError(f"内容配置 worries.json 引用了未定义 NPC：{npc_id}")
    for field in ("key", "drive_key", "title", "hint", "stress"):
        _require_str(node, field, "worries.json", index)
    urgency = node.get("urgency", 50)
    if isinstance(urgency, bool) or not isinstance(urgency, int) or not 0 <= urgency <= 100:
        raise ContentConfigError(f"内容配置 worries.json {npc_id} 的 urgency 应为 0–100 整数")
    _require_int(node, "urgency_per_tick", "worries.json", index, minimum=0)
    accepts = node.get("accepts", [])
    if not isinstance(accepts, list):
        raise ContentConfigError(f"内容配置 worries.json {npc_id} 的 accepts 应为数组")
    for row in accepts:
        if not isinstance(row, dict):
            raise ContentConfigError(f"内容配置 worries.json {npc_id} 的 accepts 项应为对象")
        item_id = _require_str(row, "item_id", "worries.json", index)
        if item_id not in item_ids:
            raise ContentConfigError(
                f"内容配置 worries.json {npc_id} 引用了未定义物品：{item_id}"
            )
        delta = row.get("relation_delta", 0)
        if not isinstance(delta, int) or isinstance(delta, bool) or delta < 0:
            raise ContentConfigError(
                f"内容配置 worries.json {npc_id} 的 relation_delta 应为非负整数"
            )
    for field in ("on_resolved", "on_self_handled"):
        if field in node and (
            not isinstance(node[field], str) or not node[field].strip()
        ):
            raise ContentConfigError(
                f"内容配置 worries.json {npc_id} 的 {field} 应为非空字符串"
            )
    return npc_id, str(node["key"])


def load_worries() -> dict:
    """加载并校验挂念演化配置：固定层（驱力/模板/转换规则/张力阈值）+ 初始挂念映射。"""
    payload = _read_json("worries.json")
    if not isinstance(payload, dict):
        raise ContentConfigError("内容配置 worries.json 应为对象")
    npc_ids = {entry["id"] for entry in load_npcs()}
    item_ids = {entry["id"] for entry in load_items()}

    threshold = payload.get("tension_threshold", 0.35)
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or threshold <= 0:
        raise ContentConfigError("内容配置 worries.json 的 tension_threshold 应为正数")

    drives = _require_list("worries.json", payload.get("drives"))
    drive_keys: set[tuple[str, str]] = set()
    for index, drive in enumerate(drives):
        if not isinstance(drive, dict):
            raise ContentConfigError(f"内容配置 worries.json 第 {index} 条驱力应为对象")
        npc_id = _require_str(drive, "npc_id", "worries.json", index)
        if npc_id not in npc_ids:
            raise ContentConfigError(f"内容配置 worries.json 驱力引用了未定义 NPC：{npc_id}")
        key = _require_str(drive, "key", "worries.json", index)
        _require_str(drive, "label", "worries.json", index)
        weight = _require_number(drive, "weight", "worries.json", index)
        if weight > 1:
            raise ContentConfigError(f"内容配置 worries.json {npc_id} 的 weight 不得超过 1")
        if (npc_id, key) in drive_keys:
            raise ContentConfigError(f"内容配置 worries.json 驱力重复：{npc_id}.{key}")
        drive_keys.add((npc_id, key))

    templates = _require_list("worries.json", payload.get("worries"))
    template_keys: set[tuple[str, str]] = set()
    for index, node in enumerate(templates):
        npc_id, key = _validate_worry_template(node, index, npc_ids, item_ids)
        if (npc_id, key) in template_keys:
            raise ContentConfigError(f"内容配置 worries.json 挂念模板重复：{npc_id}.{key}")
        if (npc_id, str(node["drive_key"])) not in drive_keys:
            raise ContentConfigError(
                f"内容配置 worries.json {npc_id}.{key} 引用了未定义驱力：{node['drive_key']}"
            )
        template_keys.add((npc_id, key))

    for node in templates:
        npc_id, key = str(node["npc_id"]), str(node["key"])
        for field in ("on_resolved", "on_self_handled"):
            target = node.get(field)
            if target and (npc_id, str(target)) not in template_keys:
                raise ContentConfigError(
                    f"内容配置 worries.json {npc_id}.{key} 的 {field} 引用了未定义挂念：{target}"
                )

    initial = payload.get("initial")
    if not isinstance(initial, dict) or not initial:
        raise ContentConfigError("内容配置 worries.json 的 initial 应为非空对象")
    for npc_id, key in initial.items():
        if npc_id not in npc_ids:
            raise ContentConfigError(f"内容配置 worries.json initial 引用了未定义 NPC：{npc_id}")
        if (npc_id, str(key)) not in template_keys:
            raise ContentConfigError(
                f"内容配置 worries.json initial 引用了未定义挂念：{npc_id}.{key}"
            )

    rules = payload.get("rules", [])
    if not isinstance(rules, list):
        raise ContentConfigError("内容配置 worries.json 的 rules 应为数组")
    seen_rules: set[str] = set()
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ContentConfigError(f"内容配置 worries.json 第 {index} 条规则应为对象")
        rule_id = _require_str(rule, "id", "worries.json", index)
        if rule_id in seen_rules:
            raise ContentConfigError(f"内容配置 worries.json 规则 id 重复：{rule_id}")
        seen_rules.add(rule_id)
        _require_str(rule, "event", "worries.json", index)
        target_npc = _require_str(rule, "target_npc", "worries.json", index)
        if target_npc not in npc_ids:
            raise ContentConfigError(f"内容配置 worries.json {rule_id} 目标 NPC 不存在：{target_npc}")
        op = _require_str(rule, "op", "worries.json", index)
        if op not in ("transfer", "worsen"):
            raise ContentConfigError(f"内容配置 worries.json {rule_id} 的 op 仅支持 transfer/worsen")
        to_worry = _require_str(rule, "to_worry", "worries.json", index)
        if (target_npc, to_worry) not in template_keys:
            raise ContentConfigError(
                f"内容配置 worries.json {rule_id} 的 to_worry 未定义：{target_npc}.{to_worry}"
            )
        _require_str(rule, "text", "worries.json", index)
        _require_number(rule, "severity", "worries.json", index)
        _require_number(rule, "relation_coeff", "worries.json", index)
        if "urgency_delta" in rule:
            _require_int(rule, "urgency_delta", "worries.json", index, minimum=0)
        if "match" in rule and not isinstance(rule["match"], dict):
            raise ContentConfigError(f"内容配置 worries.json {rule_id} 的 match 应为对象")

    return payload


def load_story() -> dict:
    """加载并校验新手村 V3 剧情配置（开场/地点/事实/人物参数/结局）。"""
    payload = _read_json("story.json")
    if not isinstance(payload, dict):
        raise ContentConfigError("内容配置 story.json 应为对象")
    for field in ("scenario_version", "opening", "locations", "facts", "zhaotu", "suwan", "shibo", "soul", "witness", "offline", "endings"):
        if field not in payload:
            raise ContentConfigError(f"内容配置 story.json 缺少字段：{field}")
    beats = _require_list("story.json", payload["opening"])
    for index, beat in enumerate(beats):
        if not isinstance(beat, dict):
            raise ContentConfigError(f"内容配置 story.json 第 {index} 条开场应为对象")
        _require_str(beat, "id", "story.json", index)
        _require_str(beat, "kind", "story.json", index)
        _require_str(beat, "text", "story.json", index)
    locations = _require_list("story.json", payload["locations"])
    location_ids: set[str] = set()
    for index, loc in enumerate(locations):
        if not isinstance(loc, dict):
            raise ContentConfigError(f"内容配置 story.json 第 {index} 个地点应为对象")
        loc_id = _require_str(loc, "id", "story.json", index)
        _require_str(loc, "name", "story.json", index)
        if loc_id in location_ids:
            raise ContentConfigError(f"内容配置 story.json 地点 id 重复：{loc_id}")
        location_ids.add(loc_id)
    if "home" not in location_ids:
        raise ContentConfigError("内容配置 story.json 必须包含 home 地点")
    facts = _require_list("story.json", payload["facts"])
    fact_keys: set[str] = set()
    for index, fact in enumerate(facts):
        if not isinstance(fact, dict):
            raise ContentConfigError(f"内容配置 story.json 第 {index} 条事实应为对象")
        key = _require_str(fact, "key", "story.json", index)
        _require_str(fact, "label", "story.json", index)
        if key in fact_keys:
            raise ContentConfigError(f"内容配置 story.json 事实 key 重复：{key}")
        fact_keys.add(key)
    if not isinstance(payload["zhaotu"], dict) or not isinstance(payload["zhaotu"].get("stages"), list):
        raise ContentConfigError("内容配置 story.json 的 zhaotu.stages 应为数组")
    if not isinstance(payload["endings"], dict) or not payload["endings"]:
        raise ContentConfigError("内容配置 story.json 的 endings 应为非空对象")
    ego = payload.get("ego")
    if not isinstance(ego, dict):
        raise ContentConfigError("内容配置 story.json 缺少 ego 对象")
    ego_default = ego.get("default")
    if not isinstance(ego_default, dict):
        raise ContentConfigError("内容配置 story.json 的 ego.default 应为对象")
    for field in ("ego_name", "past_life", "personality", "golden_finger"):
        value = ego_default.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ContentConfigError(
                f"内容配置 story.json 的 ego.default 缺少字符串字段 {field}"
            )
    entry_modes = _require_list("story.json", ego.get("entry_modes"))
    if not any(
        mode.get("key") == "soul_possess" and mode.get("enabled") is True
        for mode in entry_modes
    ):
        raise ContentConfigError(
            "内容配置 story.json 的 ego.entry_modes 必须包含已启用的 soul_possess"
        )
    for mode in entry_modes:
        _require_str(mode, "key", "story.json", 0)
        _require_str(mode, "label", "story.json", 0)
    professions = _require_list("story.json", ego.get("professions"))
    for index, profession in enumerate(professions):
        _require_str(profession, "key", "story.json", index)
        _require_str(profession, "label", "story.json", index)
        _require_str(profession, "look_line", "story.json", index)
        _require_str(profession, "dialogue_hint", "story.json", index)
        if not isinstance(profession.get("aliases"), list) or any(
            not isinstance(alias, str) or not alias.strip()
            for alias in profession["aliases"]
        ):
            raise ContentConfigError(
                f"内容配置 story.json 第 {index} 项职业 aliases 应为字符串数组"
            )
    for field in ("personalities", "golden_fingers"):
        values = ego.get(field)
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            raise ContentConfigError(
                f"内容配置 story.json 的 ego.{field} 应为非空字符串数组"
            )
    return payload


def validate_content() -> dict[str, int]:
    """启动校验：加载并交叉校验全部内容配置，返回各配置条目数。

    任一项校验失败都会抛 ContentConfigError，服务启动随即失败（不进入半可用状态）。
    """
    summary = {
        "items": len(load_items()),
        "shops": len(load_shops()),
        "quests": len(load_quests()),
        "npcs": len(load_npcs()),
        "story_config": 1,
        "realms": len(load_realms()),
        "blocked_cells": len(load_map()["blocked"]),
        "cultivation_config": 1,
        "death_config": 1,
        "possession_config": 1,
    }
    load_cultivation()
    load_death()
    load_possession()
    load_player()
    return summary


def load_quests() -> list[dict]:
    """加载并校验任务配置：目标事件已登记，引用的物品/NPC 与前置任务必须存在。"""
    item_ids = {entry["id"] for entry in load_items()}
    npc_ids = {entry["id"] for entry in load_npcs()}
    entries = _require_list("quests.json", _read_json("quests.json"))
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        quest_id = _require_str(entry, "id", "quests.json", index)
        _require_str(entry, "name", "quests.json", index)
        giver_npc_id = _require_str(entry, "giver_npc_id", "quests.json", index)
        if giver_npc_id not in npc_ids:
            raise ContentConfigError(
                f"内容配置 quests.json {quest_id} 的发布 NPC 不存在：{giver_npc_id}"
            )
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
            if relation["npc_id"] not in npc_ids:
                raise ContentConfigError(
                    f"内容配置 quests.json {quest_id} 奖励关系引用了未定义 NPC：{relation['npc_id']}"
                )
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
