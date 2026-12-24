"""修仙模块表现层：编排本模块服务，通过 FastAPI 路由对外暴露数据。

路由分两组：
- `/api/xiuxian/*`：模块地基信息（health / npcs）；
- `/api/*`：MVP 接口（player / move / talk / events / panel），路径以接口冻结表为准。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

from app.core.container import (
    active_llm_name,
    get_combat_service,
    get_cultivation_service,
    get_death_service,
    get_ego_service,
    get_idempotency_service,
    get_inspect_service,
    get_inventory_service,
    get_move_service,
    get_npc_service,
    get_panel_projection_service,
    get_player_service,
    get_possession_service,
    get_quest_service,
    get_settings,
    get_story_service,
    get_talk_service,
    get_tick_service,
    get_trade_service,
    get_world_reset_service,
)
from app.modules.xiuxian.dto.xiuxian_dto import (
    BreakthroughResultDTO,
    CombatActionRequestDTO,
    CombatStartRequestDTO,
    CombatStatusDTO,
    CombatViewDTO,
    CultivateRequestDTO,
    CultivationViewDTO,
    CreatePlayerRequestDTO,
    DeadNpcDTO,
    DeathPoolDTO,
    DialogueDTO,
    EgoUpdateRequestDTO,
    EgoViewDTO,
    EventDTO,
    EventReplayDTO,
    InventoryDropRequestDTO,
    InventoryDropResultDTO,
    InventoryUseRequestDTO,
    InventoryUseResultDTO,
    InventoryViewDTO,
    InspectDTO,
    MoveRequestDTO,
    MoveResultDTO,
    NpcSummaryDTO,
    OpeningAckRequestDTO,
    PanelProjectionDTO,
    PlayerSummaryDTO,
    PlayerViewDTO,
    ReadinessDTO,
    PossessionActionRequestDTO,
    PossessionEnterRequestDTO,
    PossessionEntryDTO,
    PossessionViewDTO,
    QuestActionRequestDTO,
    QuestEntryDTO,
    QuestReportResultDTO,
    QuestViewDTO,
    ShopViewDTO,
    StoryActionRequestDTO,
    StoryActionResultDTO,
    StoryViewDTO,
    WorldResetRequestDTO,
    WorldResetResultDTO,
    TalkRequestDTO,
    TalkResultDTO,
    TradeRequestDTO,
    TradeResultDTO,
    XiuxianModuleStatusDTO,
)
from app.modules.xiuxian.services.combat_service import CombatError, CombatService
from app.modules.xiuxian.services.cultivation_service import (
    CultivationError,
    CultivationService,
)
from app.modules.xiuxian.services.death_service import DeathService
from app.modules.xiuxian.services.ego_service import EgoError, EgoService
from app.modules.xiuxian.services.idempotency_service import (
    IdempotencyConflict,
    IdempotencyError,
    IdempotencyService,
)
from app.modules.xiuxian.services.inspect_service import InspectService
from app.modules.xiuxian.services.inventory_service import (
    InventoryError,
    InventoryService,
)
from app.modules.xiuxian.services.move_service import MoveRuleError, MoveService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.panel_projection_service import PanelProjectionService
from app.modules.xiuxian.services.player_service import PlayerError, PlayerService
from app.modules.xiuxian.services.possession_service import (
    PossessionError,
    PossessionService,
)
from app.modules.xiuxian.services.quest_service import QuestError, QuestService
from app.modules.xiuxian.services.story_service import StoryService
from app.modules.xiuxian.services.talk_service import TalkError, TalkService
from app.modules.xiuxian.services.tick_service import TickService
from app.modules.xiuxian.services.trade_service import TradeError, TradeService
from app.modules.xiuxian.services.world_reset_service import WorldResetService

router = APIRouter(prefix="/api/xiuxian", tags=["Xiuxian"])
mvp_router = APIRouter(prefix="/api", tags=["Xiuxian MVP"])


@router.get(
    "/health",
    response_model=XiuxianModuleStatusDTO,
    summary="修仙模块地基状态",
)
def xiuxian_health(
    service: NpcService = Depends(get_npc_service),
) -> XiuxianModuleStatusDTO:
    npcs = service.list_npcs()
    return XiuxianModuleStatusDTO(
        capabilities=["sqlite-state", "npc-program-layer", "llm-narrator-stub"],
        npc_count=len(npcs),
    )


@router.get(
    "/npcs",
    response_model=list[NpcSummaryDTO],
    summary="获取新手村 NPC 列表",
)
def list_npcs(
    service: NpcService = Depends(get_npc_service),
) -> list[NpcSummaryDTO]:
    return [NpcSummaryDTO.from_model(npc) for npc in service.list_npcs()]


@mvp_router.get(
    "/ready",
    response_model=ReadinessDTO,
    summary="就绪检查：数据库可读 + 版本与数据规模（供部署探针与发布核对）",
)
def readiness(
    service: TickService = Depends(get_tick_service),
) -> ReadinessDTO:
    settings = get_settings()
    repository = service.repository
    raw_tick = repository.get_state("tick_seq")
    try:
        tick_seq = int(raw_tick or 0)
    except ValueError:
        tick_seq = 0
    return ReadinessDTO(
        status="ready",
        version=settings.version,
        environment=settings.environment,
        tick_seq=tick_seq,
        players=len(repository.list_players()),
        npcs=len(repository.list_npcs()),
        latest_event_id=repository.latest_event_id(),
        llm_provider=settings.llm_provider,
        llm_active=active_llm_name(),
    )


@mvp_router.get(
    "/players",
    response_model=list[PlayerSummaryDTO],
    summary="玩家列表（只含公共字段，按 id 隔离后续所有请求）",
)
def list_players(
    service: PlayerService = Depends(get_player_service),
) -> list[PlayerSummaryDTO]:
    return service.list_players()


@mvp_router.post(
    "/players",
    response_model=PlayerSummaryDTO,
    summary="创建新玩家（按内容模板初始化出生点、属性与初始背包）",
)
def create_player(
    payload: CreatePlayerRequestDTO,
    service: PlayerService = Depends(get_player_service),
    inventory: InventoryService = Depends(get_inventory_service),
) -> PlayerSummaryDTO:
    try:
        summary = service.create_player(payload.name)
    except PlayerError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    inventory.ensure_seed(summary.id)
    return summary


@mvp_router.get(
    "/player/{player_id}",
    response_model=PlayerViewDTO,
    summary="获取玩家完整状态（地图、HUD、附近 NPC 的单一状态源）",
)
def get_player(
    player_id: str,
    service: PlayerService = Depends(get_player_service),
) -> PlayerViewDTO:
    view = service.build_view(player_id)
    if view is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return view


@mvp_router.post(
    "/move",
    response_model=MoveResultDTO,
    summary="网格移动（纯规则，不调用 LLM）",
)
def move(
    payload: MoveRequestDTO,
    service: MoveService = Depends(get_move_service),
    idempotency: IdempotencyService = Depends(get_idempotency_service),
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description="可选幂等键：重复提交同一键只执行一次并回放首次结果",
    ),
) -> MoveResultDTO:
    def handler() -> dict:
        try:
            ok, player, reason = service.move(payload.player_id, payload.dx, payload.dy)
        except MoveRuleError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

        if player is None:
            raise HTTPException(status_code=404, detail="玩家不存在")
        return MoveResultDTO(
            ok=ok,
            player_id=player.id,
            x=player.x,
            y=player.y,
            blocked=not ok,
            message=reason,
        ).model_dump()

    try:
        result, _ = idempotency.execute(
            idempotency_key, "move", payload.player_id, handler
        )
    except IdempotencyConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except IdempotencyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return result


@mvp_router.post(
    "/talk",
    response_model=TalkResultDTO,
    summary="与 NPC 对话（关系值由规则计算，叙事器只返回纯文本）",
)
def talk(
    payload: TalkRequestDTO,
    service: TalkService = Depends(get_talk_service),
    idempotency: IdempotencyService = Depends(get_idempotency_service),
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description="可选幂等键：重复提交同一键只执行一次并回放首次结果",
    ),
) -> TalkResultDTO:
    def handler() -> dict:
        try:
            result = service.talk(payload.player_id, payload.npc_id, payload.message)
        except TalkError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if result is None:
            raise HTTPException(status_code=404, detail="玩家或 NPC 不存在")
        return result.model_dump()

    try:
        result, _ = idempotency.execute(
            idempotency_key, "talk", payload.player_id, handler
        )
    except IdempotencyConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except IdempotencyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return result


@mvp_router.get(
    "/inspect/{player_id}/{npc_id}",
    response_model=InspectDTO,
    summary="观察 NPC（只读规则信息，不调用 LLM）",
)
def inspect_npc(
    player_id: str,
    npc_id: str,
    service: InspectService = Depends(get_inspect_service),
) -> InspectDTO:
    result = service.inspect(player_id, npc_id)
    if result is None:
        raise HTTPException(status_code=404, detail="玩家或 NPC 不存在")
    return result


@mvp_router.get(
    "/story/{player_id}",
    response_model=StoryViewDTO,
    summary="V3 新手村剧情视图（开场/地点/在场人物/局势/残魂/已知线索/可用行动/结局/离线摘要）",
)
def get_story(
    player_id: str,
    service: StoryService = Depends(get_story_service),
) -> StoryViewDTO:
    view = service.view(player_id)
    if view is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return view


@mvp_router.get(
    "/ego/{player_id}",
    response_model=EgoViewDTO,
    summary="读取原我（灵魂）档案与建卡选项",
)
def get_ego(
    player_id: str,
    service: EgoService = Depends(get_ego_service),
) -> EgoViewDTO:
    view = service.get_view(player_id)
    if view is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return view


@mvp_router.put(
    "/ego/{player_id}",
    response_model=EgoViewDTO,
    summary="保存原我档案（首次建卡或跳过默认原我）",
)
def put_ego(
    player_id: str,
    payload: EgoUpdateRequestDTO,
    service: EgoService = Depends(get_ego_service),
) -> EgoViewDTO:
    try:
        return service.save_profile(player_id, payload)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="玩家不存在") from error
    except EgoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@mvp_router.post(
    "/story/action",
    response_model=StoryActionResultDTO,
    summary="执行 V3 剧情行动（规则结算优先，再由叙事器生成台词）",
)
def story_action(
    payload: StoryActionRequestDTO,
    service: StoryService = Depends(get_story_service),
) -> StoryActionResultDTO:
    try:
        return service.apply_action(
            payload.player_id, payload.action, payload.params, seed=payload.seed
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail="玩家不存在") from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@mvp_router.post(
    "/story/opening/ack",
    status_code=204,
    summary="确认开场已展示（幂等，刷新不重复播开场）",
)
def story_opening_ack(
    payload: OpeningAckRequestDTO,
    service: StoryService = Depends(get_story_service),
) -> Response:
    try:
        service.apply_action(payload.player_id, "ack_opening")
    except KeyError as error:
        raise HTTPException(status_code=404, detail="玩家不存在") from error
    return Response(status_code=204)


@mvp_router.post(
    "/world/reset",
    response_model=WorldResetResultDTO,
    summary="重置新手村世界（清空全部存档并重建陈平开局，需 confirm=true 二次确认）",
)
def reset_world(
    payload: WorldResetRequestDTO,
    service: WorldResetService = Depends(get_world_reset_service),
) -> WorldResetResultDTO:
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="需要确认重置世界")
    result = service.reset()
    return WorldResetResultDTO(**result)


@mvp_router.get(
    "/events",
    response_model=list[EventDTO],
    summary="按事件 id 游标增量拉取世界事件（支持加载更早历史）",
)
def list_events(
    since: int = Query(default=0, description="只返回 id 大于该值的事件"),
    limit: int = Query(default=50, ge=1, le=200, description="单次返回条数上限"),
    before: int | None = Query(
        default=None, ge=1, description="只返回 id 小于该值的事件（用于加载更多历史）"
    ),
    tail: bool = Query(
        default=False, description="返回最近 limit 条（事件流首屏，仍按 id 升序）"
    ),
    player_id: str | None = Query(
        default=None,
        description="按玩家过滤：只返回公共事件 + 该玩家自己的私有事件",
    ),
    service: TickService = Depends(get_tick_service),
) -> list[EventDTO]:
    if since < 0:
        raise HTTPException(status_code=400, detail="since 必须为非负整数")
    if tail:
        latest = service.repository.latest_event_id()
        events = (
            service.repository.list_events(
                since=since, limit=limit, before=latest + 1, player_id=player_id
            )
            if latest
            else []
        )
    else:
        events = service.repository.list_events(
            since=since, limit=limit, before=before, player_id=player_id
        )
    return [EventDTO.from_model(event) for event in events]


@mvp_router.get(
    "/events/replay",
    response_model=EventReplayDTO,
    summary="按事件 id 区间回放（审计世界按节拍演进）",
)
def replay_events(
    from_id: int = Query(default=0, ge=0, alias="from", description="起始 id（不含）"),
    to_id: int = Query(default=0, ge=0, alias="to", description="结束 id（含），0 表示不设上限"),
    limit: int = Query(default=200, ge=1, le=1000, description="单次回放上限"),
    service: TickService = Depends(get_tick_service),
) -> EventReplayDTO:
    if to_id and to_id < from_id:
        raise HTTPException(status_code=400, detail="to 必须不小于 from")
    events = service.repository.list_events(
        since=from_id,
        limit=limit,
        until=to_id or None,
    )
    return EventReplayDTO(
        from_id=from_id,
        to_id=to_id or (events[-1].id if events else from_id),
        count=len(events),
        events=[EventDTO.from_model(event) for event in events],
    )


@mvp_router.get(
    "/dialogues",
    response_model=list[DialogueDTO],
    summary="读取与指定 NPC 的最近对话历史（MVP-25 对话历史以后端为准）",
)
def list_dialogues(
    player_id: str = Query(description="玩家 id"),
    npc_id: str = Query(description="NPC id"),
    limit: int = Query(default=5, ge=1, le=20, description="最近 N 条"),
    service: TalkService = Depends(get_talk_service),
) -> list[DialogueDTO]:
    dialogues = service.list_dialogues(player_id, npc_id, limit=limit)
    if dialogues is None:
        raise HTTPException(status_code=404, detail="玩家或 NPC 不存在")
    return [DialogueDTO.from_model(item) for item in dialogues]


@mvp_router.get(
    "/inventory/{player_id}",
    response_model=InventoryViewDTO,
    summary="读取玩家背包（物品与数量全部来自后端）",
)
def get_inventory(
    player_id: str,
    service: InventoryService = Depends(get_inventory_service),
) -> InventoryViewDTO:
    view = service.view(player_id)
    if view is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return InventoryViewDTO(**view)


@mvp_router.post(
    "/inventory/use",
    response_model=InventoryUseResultDTO,
    summary="使用物品（效果由后端结算并落库）",
)
def use_inventory_item(
    payload: InventoryUseRequestDTO,
    service: InventoryService = Depends(get_inventory_service),
) -> InventoryUseResultDTO:
    try:
        result = service.use(
            payload.player_id, payload.item_id, payload.quantity
        )
    except InventoryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return InventoryUseResultDTO(**result)


@mvp_router.post(
    "/inventory/drop",
    response_model=InventoryDropResultDTO,
    summary="丢弃物品（数量不足拒绝，扣到 0 自动清理）",
)
def drop_inventory_item(
    payload: InventoryDropRequestDTO,
    service: InventoryService = Depends(get_inventory_service),
) -> InventoryDropResultDTO:
    try:
        result = service.drop(
            payload.player_id, payload.item_id, payload.quantity
        )
    except InventoryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return InventoryDropResultDTO(**result)


@mvp_router.get(
    "/shop/{npc_id}",
    response_model=ShopViewDTO,
    summary="读取 NPC 商店（价格与库存全部来自后端）",
)
def get_shop(
    npc_id: str,
    service: TradeService = Depends(get_trade_service),
) -> ShopViewDTO:
    view = service.shop_view(npc_id)
    if view is None:
        raise HTTPException(status_code=404, detail="NPC 不存在")
    return ShopViewDTO(**view)


@mvp_router.post(
    "/trade",
    response_model=TradeResultDTO,
    summary="买卖或赠送（单事务结算，余额与库存不会为负）",
)
def trade(
    payload: TradeRequestDTO,
    service: TradeService = Depends(get_trade_service),
) -> TradeResultDTO:
    try:
        result = service.trade(
            payload.player_id,
            payload.npc_id,
            payload.item_id,
            payload.quantity,
            payload.direction,
        )
    except TradeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return TradeResultDTO(**result)


@mvp_router.get(
    "/quests/{player_id}",
    response_model=QuestViewDTO,
    summary="读取玩家任务列表（状态、进度与可交付标记全部由后端计算）",
)
def list_quests(
    player_id: str,
    service: QuestService = Depends(get_quest_service),
) -> QuestViewDTO:
    view = service.view(player_id)
    if view is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return QuestViewDTO(**view)


@mvp_router.post(
    "/quests/accept",
    response_model=QuestEntryDTO,
    summary="接取任务（available → active，非法状态转换被拒）",
)
def accept_quest(
    payload: QuestActionRequestDTO,
    service: QuestService = Depends(get_quest_service),
) -> QuestEntryDTO:
    try:
        entry = service.accept(payload.player_id, payload.quest_id)
    except QuestError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if entry is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return QuestEntryDTO(**entry)


@mvp_router.post(
    "/quests/report",
    response_model=QuestReportResultDTO,
    summary="交付任务（目标达成后由后端结算奖励，active → completed）",
)
def report_quest(
    payload: QuestActionRequestDTO,
    service: QuestService = Depends(get_quest_service),
) -> QuestReportResultDTO:
    try:
        result = service.report(payload.player_id, payload.quest_id)
    except QuestError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return QuestReportResultDTO(**result)


@mvp_router.get(
    "/cultivation/{player_id}",
    response_model=CultivationViewDTO,
    summary="读取修炼进度（修为、境界阈值与每日上限由后端计算）",
)
def get_cultivation(
    player_id: str,
    service: CultivationService = Depends(get_cultivation_service),
) -> CultivationViewDTO:
    view = service.view(player_id)
    if view is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return CultivationViewDTO(**view)


@mvp_router.post(
    "/cultivate",
    response_model=CultivationViewDTO,
    summary="修炼一次（收益与每日上限由后端规则结算）",
)
def cultivate(
    payload: CultivateRequestDTO,
    service: CultivationService = Depends(get_cultivation_service),
) -> CultivationViewDTO:
    try:
        result = service.train(payload.player_id)
    except CultivationError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return CultivationViewDTO(**result)


@mvp_router.post(
    "/breakthrough",
    response_model=BreakthroughResultDTO,
    summary="突破境界（概率与随机种子由后端生成并落库可审计）",
)
def breakthrough(
    payload: CultivateRequestDTO,
    service: CultivationService = Depends(get_cultivation_service),
) -> BreakthroughResultDTO:
    try:
        result = service.breakthrough(payload.player_id)
    except CultivationError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return BreakthroughResultDTO(**result)


@mvp_router.get(
    "/combat/{player_id}",
    response_model=CombatStatusDTO,
    summary="读取当前战斗（结构化战报与叙事文本分离）",
)
def get_combat(
    player_id: str,
    service: CombatService = Depends(get_combat_service),
) -> CombatStatusDTO:
    state = service.current(player_id)
    if state is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return CombatStatusDTO(**state)


@mvp_router.post(
    "/combat/start",
    response_model=CombatViewDTO,
    summary="开始战斗（随机种子落库，可复算整场战斗）",
)
def start_combat(
    payload: CombatStartRequestDTO,
    service: CombatService = Depends(get_combat_service),
) -> CombatViewDTO:
    try:
        result = service.start(payload.player_id, payload.npc_id)
    except CombatError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return CombatViewDTO(**result)


@mvp_router.post(
    "/combat/action",
    response_model=CombatViewDTO,
    summary="执行战斗回合（攻击/防守/脱身，数值全部后端结算）",
)
def act_combat(
    payload: CombatActionRequestDTO,
    service: CombatService = Depends(get_combat_service),
) -> CombatViewDTO:
    try:
        result = service.act(payload.player_id, payload.action)
    except CombatError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return CombatViewDTO(**result)


@mvp_router.get(
    "/dead-npcs",
    response_model=DeathPoolDTO,
    summary="夺舍候选池（玩家击杀且在有效世界日内的 NPC）",
)
def list_dead_npcs(
    within_days: int | None = Query(
        default=None, ge=1, le=30, description="临时收窄窗口（世界日）"
    ),
    service: DeathService = Depends(get_death_service),
) -> DeathPoolDTO:
    return DeathPoolDTO(**service.pool(within_days))


@mvp_router.get(
    "/possession/{player_id}",
    response_model=PossessionViewDTO,
    summary="读取魂穿状态（原生/接管/代管/残魂）",
)
def get_possession(
    player_id: str,
    service: PossessionService = Depends(get_possession_service),
) -> PossessionViewDTO:
    view = service.view(player_id)
    if view is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return PossessionViewDTO(**view)


@mvp_router.post(
    "/possession/enter",
    response_model=PossessionEntryDTO,
    summary="接管死亡躯体（先到先得 + 短锁 + 旧识怀疑掷点）",
)
def enter_possession(
    payload: PossessionEnterRequestDTO,
    service: PossessionService = Depends(get_possession_service),
) -> PossessionEntryDTO:
    try:
        entry = service.enter(payload.player_id, payload.npc_id)
    except PossessionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if entry is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return PossessionEntryDTO(**entry)


@mvp_router.post(
    "/possession/advance",
    response_model=PossessionEntryDTO,
    summary="推进魂穿状态（接管→代管→残魂，非法转换被拒）",
)
def advance_possession(
    payload: PossessionActionRequestDTO,
    service: PossessionService = Depends(get_possession_service),
) -> PossessionEntryDTO:
    try:
        entry = service.advance(payload.player_id)
    except PossessionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if entry is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return PossessionEntryDTO(**entry)


@mvp_router.post(
    "/possession/release",
    response_model=PossessionViewDTO,
    summary="回归原生状态（残魂不可回归）",
)
def release_possession(
    payload: PossessionActionRequestDTO,
    service: PossessionService = Depends(get_possession_service),
) -> PossessionViewDTO:
    try:
        view = service.release(payload.player_id)
    except PossessionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if view is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return PossessionViewDTO(**view)


@mvp_router.get(
    "/panel/{player_id}",
    response_model=PanelProjectionDTO,
    summary="玩家面板投影（玩家、关系、背包与任务进度）",
)
def get_panel_projection(
    player_id: str,
    service: PanelProjectionService = Depends(get_panel_projection_service),
) -> PanelProjectionDTO:
    projection = service.project(player_id)
    if projection is None:
        raise HTTPException(status_code=404, detail="玩家不存在")
    return projection
