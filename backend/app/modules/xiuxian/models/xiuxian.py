"""修仙领域模型：玩家、NPC、关系、对话日志与世界事件（字段对齐 docs/真实修仙ol.md）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class Player(BaseModel):
    id: str
    name: str
    x: int = 0
    y: int = 0
    realm: str = "炼气一层"
    stats: dict[str, int] = Field(
        default_factory=lambda: {"str": 50, "agi": 50, "spi": 50, "luk": 50}
    )
    conditions: list[dict[str, str]] = Field(default_factory=list)
    task_progress: int = 0
    hp: int = 100
    max_hp: int = 100
    spirit_stones: int = 100
    cultivation: int = 0


class Npc(BaseModel):
    id: str
    name: str
    role: str = ""
    x: int = 0
    y: int = 0
    current_goal: str = ""
    personality: str = ""
    realm: str = "炼气一层"
    # 由内容配置提供的权威人物设定（年龄/出身/背景等），LLM 只能引用不得编造
    profile: dict[str, str] = Field(default_factory=dict)
    last_dialogue: dict[str, str] = Field(default_factory=dict)
    anchor_type: str = "free"
    last_materialized_at: str | None = None
    parents: str | None = None
    sect: str | None = None
    hp: int = 100
    max_hp: int = 100
    attack: int = 10
    defense: int = 3
    status: str = "alive"
    died_tick: int = 0
    killer_type: str = ""
    killer_id: str | None = None

    @property
    def is_alive(self) -> bool:
        return self.status == "alive"


class NpcWorry(BaseModel):
    """NPC 当前挂念：状态驱动的主线索，每个 NPC 同时只存一条。"""

    npc_id: str
    worry_key: str
    title: str
    hint: str = ""
    stress: str = ""
    stage: str = "active"
    urgency: int = 50
    cause_event: str = ""
    ticks_pending: int = 0
    updated_at: str = ""


class Relation(BaseModel):
    player_id: str
    npc_id: str
    value: int = 50
    tags: list[str] = Field(default_factory=list)


class Dialogue(BaseModel):
    id: int | None = None
    player_id: str
    npc_id: str
    player_msg: str
    npc_reply: str
    created_at: str = ""


class WorldEvent(BaseModel):
    id: int | None = None
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""
    # 可见范围：public 世界共享，private 仅 owner_player_id 本人可见（M5-04）
    scope: str = "public"
    owner_player_id: str | None = None


class Item(BaseModel):
    """物品定义（来自 content/items.json，落库后作为运行时权威）。"""

    id: str
    name: str
    kind: str = "misc"
    description: str = ""
    stackable: bool = True
    effect: dict[str, Any] = Field(default_factory=dict)


class InventoryEntry(BaseModel):
    """背包条目：数量恒为非负整数，由服务层规则保证。"""

    player_id: str
    item_id: str
    quantity: int = 0


class ShopStock(BaseModel):
    """商店库存：价格与库存都由内容配置初始化，运行时由交易服务维护。"""

    npc_id: str
    item_id: str
    price: int = 1
    stock: int = 0


class Quest(BaseModel):
    """任务定义（来自 content/quests.json，落库后作为运行时权威）。

    objective 约定：{event_type, count, npc_id?, item_id?, direction?}，
    `count` 为达成目标所需事件次数；time_limit_ticks 大于 0 表示限时节拍数。
    """

    id: str
    name: str
    description: str = ""
    giver_npc_id: str = ""
    objective: dict[str, Any] = Field(default_factory=dict)
    rewards: dict[str, Any] = Field(default_factory=dict)
    prerequisite_quest_id: str | None = None
    time_limit_ticks: int = 0


class PlayerQuest(BaseModel):
    """玩家任务状态：状态机 available → active → completed / failed。"""

    player_id: str
    quest_id: str
    status: str = "available"
    progress: int = 0
    target: int = 1
    accepted_tick: int = 0
    deadline_tick: int = 0
    accepted_at: str = ""
    updated_at: str = ""


class Combat(BaseModel):
    """战斗实例：数值日志与叙事文本分离，seed + round 可复算每回合掷点。"""

    id: int | None = None
    player_id: str
    npc_id: str
    status: str = "active"
    player_hp: int = 0
    npc_hp: int = 0
    round: int = 1
    log: list[dict] = Field(default_factory=list)
    seed: int = 0
    modifiers: dict = Field(default_factory=dict)
    witness: dict = Field(default_factory=dict)
    context: dict = Field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
