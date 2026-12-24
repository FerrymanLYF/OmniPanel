"""修仙模块数据传输对象：Controller 与前端之间的契约。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.modules.xiuxian.models.xiuxian import Npc, Player


class XiuxianModuleStatusDTO(BaseModel):
    module: str = "xiuxian"
    status: str = "foundation"
    capabilities: list[str] = Field(default_factory=list)
    npc_count: int = 0


class NpcSummaryDTO(BaseModel):
    id: str
    name: str
    role: str
    x: int
    y: int
    current_goal: str

    @classmethod
    def from_model(cls, npc: Npc) -> "NpcSummaryDTO":
        return cls(
            id=npc.id,
            name=npc.name,
            role=npc.role,
            x=npc.x,
            y=npc.y,
            current_goal=npc.current_goal,
        )


class RelationBriefDTO(BaseModel):
    npc_id: str
    value: int
    attitude: str

    @classmethod
    def from_model(cls, player_id: str, npc_id: str, relation) -> "RelationBriefDTO":
        from app.modules.xiuxian.services.llm_narrator import attitude_label

        return cls(npc_id=npc_id, value=relation.value, attitude=attitude_label(relation.value))


class NpcBriefDTO(BaseModel):
    id: str
    name: str
    role: str
    x: int
    y: int
    current_goal: str
    relation: RelationBriefDTO
    memory_summary: str = ""
    has_shop: bool = False
    status: str = "alive"
    # 渐进式认知阶段：none 未相识 / met 初识（仅名字+动作）/ observed 观察过（完整资料）
    discovery: str = "none"

    @classmethod
    def from_model(
        cls,
        npc: Npc,
        relation,
        player_id: str = "",
        has_shop: bool = False,
        discovery: str = "none",
    ) -> "NpcBriefDTO":
        return cls(
            id=npc.id,
            name=npc.name,
            role=npc.role,
            x=npc.x,
            y=npc.y,
            current_goal=npc.current_goal,
            relation=RelationBriefDTO.from_model("", npc.id, relation),
            memory_summary=(npc.last_dialogue or {}).get(player_id, ""),
            has_shop=has_shop,
            status=npc.status,
            discovery=discovery,
        )


class MapMetaDTO(BaseModel):
    width: int
    height: int
    blocked: list[list[int]]


class PlayerSummaryDTO(BaseModel):
    """玩家列表投影：只含公共字段，不泄露背包、关系与记忆等私有数据。"""

    id: str
    name: str
    realm: str
    x: int
    y: int
    hp: int
    max_hp: int

    @classmethod
    def from_model(cls, player) -> "PlayerSummaryDTO":
        return cls(
            id=player.id,
            name=player.name,
            realm=player.realm,
            x=player.x,
            y=player.y,
            hp=player.hp,
            max_hp=player.max_hp,
        )


class CreatePlayerRequestDTO(BaseModel):
    name: str | None = Field(default=None, max_length=16)


class PlayerViewDTO(BaseModel):
    id: str
    name: str
    x: int
    y: int
    realm: str
    stats: dict[str, int]
    conditions: list[dict[str, str]]
    task_progress: int
    nearby_npcs: list[NpcBriefDTO]
    map: MapMetaDTO


class MoveRequestDTO(BaseModel):
    player_id: str
    dx: int
    dy: int


class MoveResultDTO(BaseModel):
    ok: bool
    player_id: str
    x: int
    y: int
    blocked: bool = False
    message: str = ""


class TalkRequestDTO(BaseModel):
    player_id: str
    npc_id: str
    message: str = Field(min_length=1, max_length=200)


class ActionResultDTO(BaseModel):
    """对话意图触发的规则结算结果（数值由代码计算，LLM 不参与）。"""

    intent: str
    label: str
    relation_delta: int = 0
    worry_key: str = ""
    text: str = ""
    brief: str = ""


class TalkResultDTO(BaseModel):
    reply: str
    state_changed: bool
    relation_delta: int
    memory_summary: str = ""
    source: str = "template"
    intent: str = ""
    scene_text: str = ""
    action_result: ActionResultDTO | None = None


class NpcCarryItemDTO(BaseModel):
    """NPC 身上一件玩家可见的物品（静态装束或动态持有物）。"""

    key: str
    name: str
    description: str = ""
    concealed: bool = False
    quantity: int = 1
    source: str = "content"  # content=静态装束/暗物, gift=动态持有物


class NpcBodySlotDTO(BaseModel):
    """NPC 身上一个固定槽位的可见物品列表；空列表表示「看不清」。"""

    key: str
    label: str
    items: list[NpcCarryItemDTO] = Field(default_factory=list)


class InspectDTO(BaseModel):
    """观察 NPC 的只读规则信息（不调用 LLM，禁止编造数据库外设定）。"""

    npc_id: str
    name: str
    role: str
    realm: str
    status: str
    status_label: str
    current_goal: str
    relation_value: int
    attitude: str
    profile: dict[str, str] = Field(default_factory=dict)
    appearance: dict[str, str] = Field(default_factory=dict)
    observed: bool = True
    worry: dict | None = None
    secondary_worry: dict | None = None
    story_hints: list[str] = Field(default_factory=list)
    possession_eligible: bool = False
    possession_note: str = ""
    observation: str = ""
    mood_label: str = ""
    lines: list[str] = Field(default_factory=list)
    body: list[NpcBodySlotDTO] = Field(default_factory=list)


class StoryBeatDTO(BaseModel):
    id: str
    kind: str
    speaker: str = ""
    text: str


class StoryLocationDTO(BaseModel):
    id: str
    name: str
    description: str = ""


class StoryDilemmaDTO(BaseModel):
    stage: str = ""
    stage_label: str = ""
    pressure_line: str = ""
    patience_line: str = ""
    hint: str = ""
    window_open: bool = True
    scene_scope: str = ""


class StorySoulDTO(BaseModel):
    state_label: str = ""
    hint: str = ""
    sync_band: str = ""


class StoryFactDTO(BaseModel):
    key: str
    label: str


class StoryActionOptionDTO(BaseModel):
    key: str
    label: str
    text: str = ""
    target_npc_id: str = ""
    location: str = ""
    params: dict = Field(default_factory=dict)


class StoryEndingDTO(BaseModel):
    key: str
    title: str
    summary: str = ""


class StoryViewDTO(BaseModel):
    player_id: str
    scenario_version: str = "v3"
    opening: dict
    location: StoryLocationDTO
    locations: list[StoryLocationDTO] = Field(default_factory=list)
    actors: list[NpcBriefDTO] = Field(default_factory=list)
    dilemma: StoryDilemmaDTO
    soul: StorySoulDTO
    known_facts: list[StoryFactDTO] = Field(default_factory=list)
    available_actions: list[StoryActionOptionDTO] = Field(default_factory=list)
    ending: StoryEndingDTO | None = None
    offline_summary: list[str] = Field(default_factory=list)
    combat: dict | None = None
    debug: dict = Field(default_factory=dict)


class StoryActionRequestDTO(BaseModel):
    player_id: str
    action: str
    params: dict = Field(default_factory=dict)
    seed: int | None = None


class StoryActionResultDTO(BaseModel):
    ok: bool = True
    action: str
    label: str
    rule_text: str = ""
    brief: str = ""
    speaker_npc_id: str = ""
    reply: str = ""
    source: str = "rule"
    state_changed: bool = False
    intent: str = ""
    relation_delta: int = 0
    llm_narrate: bool = False
    scene_text: str = ""
    debug: dict = Field(default_factory=dict)


class OpeningAckRequestDTO(BaseModel):
    player_id: str


class WorldResetRequestDTO(BaseModel):
    confirm: bool = False


class WorldResetResultDTO(BaseModel):
    ok: bool = True
    message: str = ""
    player_id: str = ""
    player_name: str = ""
    npc_count: int = 0
    tick_seq: int = 0


class EgoProfileDTO(BaseModel):
    ego_name: str
    past_life: str
    personality: str
    golden_finger: str
    entry_mode: str = "soul_possess"
    extra: str = ""
    skipped: bool = False


class EgoOptionDTO(BaseModel):
    key: str
    label: str
    enabled: bool = True


class EgoOptionsDTO(BaseModel):
    entry_modes: list[EgoOptionDTO] = Field(default_factory=list)
    professions: list[EgoOptionDTO] = Field(default_factory=list)
    personalities: list[str] = Field(default_factory=list)
    golden_fingers: list[str] = Field(default_factory=list)


class EgoViewDTO(BaseModel):
    player_id: str
    profile: EgoProfileDTO | None = None
    options: EgoOptionsDTO


class EgoUpdateRequestDTO(BaseModel):
    ego_name: str = ""
    past_life: str = ""
    personality: str = ""
    golden_finger: str = ""
    entry_mode: str = "soul_possess"
    extra: str = ""
    skip: bool = False


class DialogueDTO(BaseModel):
    id: int | None = None
    player_id: str
    npc_id: str
    player_msg: str
    npc_reply: str
    created_at: str

    @classmethod
    def from_model(cls, dialogue) -> "DialogueDTO":
        return cls(
            id=dialogue.id,
            player_id=dialogue.player_id,
            npc_id=dialogue.npc_id,
            player_msg=dialogue.player_msg,
            npc_reply=dialogue.npc_reply,
            created_at=dialogue.created_at,
        )


class ReadinessDTO(BaseModel):
    """就绪检查：数据库可读 + 版本与数据规模，供部署探针与发布核对。"""

    status: str
    version: str
    environment: str
    tick_seq: int
    players: int
    npcs: int
    latest_event_id: int
    llm_provider: str
    llm_active: str = "stub"


class EventDTO(BaseModel):
    id: int
    type: str
    payload: dict
    created_at: str
    scope: str = "public"
    owner_player_id: str | None = None

    @classmethod
    def from_model(cls, event) -> "EventDTO":
        return cls(
            id=event.id,
            type=event.type,
            payload=event.payload,
            created_at=event.created_at,
            scope=event.scope,
            owner_player_id=event.owner_player_id,
        )


class EventReplayDTO(BaseModel):
    """事件区间回放结果：用于审计世界按节拍演进的过程。"""

    from_id: int
    to_id: int
    count: int
    events: list[EventDTO]


class InventoryItemDTO(BaseModel):
    item_id: str
    name: str
    kind: str
    description: str = ""
    quantity: int
    effect: dict = Field(default_factory=dict)


class InventoryViewDTO(BaseModel):
    player_id: str
    hp: int
    max_hp: int
    spirit_stones: int
    items: list[InventoryItemDTO] = Field(default_factory=list)


class InventoryUseRequestDTO(BaseModel):
    player_id: str
    item_id: str
    quantity: int = Field(default=1, ge=1, le=99)


class InventoryUseResultDTO(BaseModel):
    ok: bool
    hp: int
    max_hp: int
    remaining: int
    message: str


class InventoryDropRequestDTO(BaseModel):
    player_id: str
    item_id: str
    quantity: int = Field(default=1, ge=1, le=99)


class InventoryDropResultDTO(BaseModel):
    ok: bool
    remaining: int


class ShopItemDTO(BaseModel):
    item_id: str
    name: str
    kind: str
    description: str = ""
    price: int
    stock: int


class ShopViewDTO(BaseModel):
    npc_id: str
    name: str
    items: list[ShopItemDTO] = Field(default_factory=list)


class TradeRequestDTO(BaseModel):
    player_id: str
    npc_id: str
    item_id: str
    quantity: int = Field(default=1, ge=1, le=99)
    direction: Literal["buy", "sell", "gift"]


class TradeResultDTO(BaseModel):
    ok: bool
    direction: str
    spirit_stones: int
    stock: int
    inventory_quantity: int
    message: str


class RelationViewDTO(BaseModel):
    npc_id: str
    value: int
    attitude: str


class QuestEntryDTO(BaseModel):
    """任务投影：状态、进度与可否接取/交付全部由后端计算，前端只渲染。"""

    quest_id: str
    name: str
    description: str = ""
    giver_npc_id: str = ""
    status: Literal["available", "active", "completed", "failed"]
    progress: int = 0
    target: int = 1
    objective: dict = Field(default_factory=dict)
    rewards: dict = Field(default_factory=dict)
    prerequisite_quest_id: str | None = None
    time_limit_ticks: int = 0
    accepted_at: str = ""
    deadline_tick: int = 0
    can_accept: bool = False
    can_report: bool = False


class QuestViewDTO(BaseModel):
    player_id: str
    quests: list[QuestEntryDTO] = Field(default_factory=list)


class QuestActionRequestDTO(BaseModel):
    player_id: str
    quest_id: str


class QuestRewardResultDTO(BaseModel):
    spirit_stones: int = 0
    items: list[dict] = Field(default_factory=list)
    relation_value: int | None = None


class QuestReportResultDTO(BaseModel):
    ok: bool
    quest: QuestEntryDTO
    rewards: QuestRewardResultDTO


class CultivationViewDTO(BaseModel):
    """修炼投影：修为、境界阈值与每日进度全部由后端计算。"""

    player_id: str
    realm: str
    order: int
    cultivation: int
    required: int
    progress_percent: int
    next_realm: str = ""
    is_max_realm: bool = False
    can_breakthrough: bool = False
    daily_used: int = 0
    daily_cap: int = 0
    gained: int = 0
    message: str = ""
    golden_fingers: list[str] = Field(default_factory=list)


class BreakthroughResultDTO(BaseModel):
    """突破结果：概率、掷点与随机种子一并返回，便于复算审计。"""

    ok: bool
    success: bool
    from_realm: str
    to_realm: str
    realm: str
    cultivation: int
    chance: int
    roll: int
    seed: int
    penalty: int = 0
    golden_finger: str | None = None
    record_id: int
    message: str
    golden_fingers: list[str] = Field(default_factory=list)


class CultivateRequestDTO(BaseModel):
    player_id: str


class CombatViewDTO(BaseModel):
    """战斗投影：结构化 log 与叙事文本分离，seed 可用于复算整场战斗。"""

    combat_id: int | None = None
    player_id: str
    npc_id: str
    npc_name: str = ""
    status: str = "active"
    round: int = 1
    player_hp: int = 0
    player_max_hp: int = 0
    npc_hp: int = 0
    npc_max_hp: int = 0
    seed: int = 0
    log: list[dict] = Field(default_factory=list)
    narrative: list[str] = Field(default_factory=list)
    finished: bool = False


class CombatStatusDTO(BaseModel):
    player_id: str
    combat: CombatViewDTO | None = None


class CombatStartRequestDTO(BaseModel):
    player_id: str
    npc_id: str


class CombatActionRequestDTO(BaseModel):
    player_id: str
    action: Literal["attack", "defend", "flee"]


class DeadNpcDTO(BaseModel):
    npc_id: str
    name: str
    role: str = ""
    x: int
    y: int
    died_tick: int
    died_day: int
    killer_type: str
    killer_id: str | None = None
    age_ticks: int


class DeathPoolDTO(BaseModel):
    current_tick: int
    current_day: int
    world_day_ticks: int
    window_days: int
    window_ticks: int
    npcs: list[DeadNpcDTO] = Field(default_factory=list)


class PossessionEntryDTO(BaseModel):
    """魂穿记录投影：状态、锁定与旧识怀疑掷点全部由后端给出。"""

    possession_id: int | None = None
    player_id: str
    npc_id: str
    npc_name: str = ""
    state: Literal["takeover", "proxy", "remnant"]
    lock_until_tick: int = 0
    suspicion_roll: int = 0
    suspicion_threshold: int = 0
    detected: bool = False
    seed: int = 0
    ended_tick: int = 0
    created_at: str = ""
    message: str = ""


class PossessionViewDTO(BaseModel):
    player_id: str
    state: Literal["native", "takeover", "proxy", "remnant"]
    possession: PossessionEntryDTO | None = None
    history: list[PossessionEntryDTO] = Field(default_factory=list)
    message: str = ""


class PossessionEnterRequestDTO(BaseModel):
    player_id: str
    npc_id: str


class PossessionActionRequestDTO(BaseModel):
    player_id: str


class PanelProjectionDTO(BaseModel):
    player_id: str
    name: str
    x: int
    y: int
    realm: str
    stats: dict[str, int]
    conditions: list[dict[str, str]]
    task_progress: int
    hp: int = 100
    max_hp: int = 100
    spirit_stones: int = 0
    relations: list[RelationViewDTO]
    inventory: list[InventoryItemDTO] = Field(default_factory=list)
    quests: list[QuestEntryDTO] = Field(default_factory=list)
    cultivation: CultivationViewDTO | None = None
    combat: CombatViewDTO | None = None
    possession_state: str = "native"
    possession: PossessionEntryDTO | None = None
    golden_fingers: list[str] = Field(default_factory=list)
