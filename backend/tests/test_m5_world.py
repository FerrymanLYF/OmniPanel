"""M5-03 共享世界一致性：双玩家读取同一 NPC/库存/死亡状态，事件顺序一致。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatError, CombatService
from app.modules.xiuxian.services.death_service import DeathService
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.player_service import PlayerService
from app.modules.xiuxian.services.talk_service import TalkError, TalkService
from app.modules.xiuxian.services.trade_service import TradeError, TradeService

SECOND_PLAYER = "player_second"


def _setup(
    tmp_path: Path,
) -> tuple[SqliteXiuxianRepository, EventService, InventoryService]:
    repository = SqliteXiuxianRepository(tmp_path / "world.db")
    npcs = NpcService(repository)
    npcs.ensure_seed()
    npcs.sync_stats()

    events = EventService(repository)
    inventory = InventoryService(repository, events)
    inventory.sync_content()
    inventory.ensure_seed("player_default")

    created = PlayerService(repository).create_player("阿青")
    inventory.ensure_seed(created.id)
    repository.set_state("second_player_id", created.id)
    return repository, events, inventory


def _second(repository: SqliteXiuxianRepository) -> str:
    return repository.get_state("second_player_id") or SECOND_PLAYER


def _shop_stock(view: dict, item_id: str) -> int:
    for entry in view["items"]:
        if entry["item_id"] == item_id:
            return entry["stock"]
    raise AssertionError(f"商店没有 {item_id}")


def test_shop_stock_is_shared_between_players(tmp_path: Path) -> None:
    repository, events, inventory = _setup(tmp_path)
    trade = TradeService(repository, inventory, events)
    trade.sync_content()
    second = _second(repository)

    before = _shop_stock(trade.shop_view("npc_liuniang"), "item_heal_pill")
    trade.trade("player_default", "npc_liuniang", "item_heal_pill", 1, "buy")

    # 玩家 B 打开同一家店，看到的是扣减后的同一库存
    after_second = _shop_stock(trade.shop_view("npc_liuniang"), "item_heal_pill")
    assert after_second == before - 1

    trade.trade(second, "npc_liuniang", "item_heal_pill", 1, "buy")
    assert _shop_stock(trade.shop_view("npc_liuniang"), "item_heal_pill") == before - 2

    # 库存是共享世界状态，背包仍是各自私有
    assert repository.get_inventory_entry("player_default", "item_heal_pill").quantity == 3
    assert repository.get_inventory_entry(second, "item_heal_pill").quantity == 3


def test_dead_npc_state_is_shared_between_players(tmp_path: Path) -> None:
    repository, events, inventory = _setup(tmp_path)
    second = _second(repository)

    combat = CombatService(repository, events)
    combat.start("player_default", "npc_qinghe", seed=42)
    for _ in range(40):
        view = combat.act("player_default", "attack")
        if view is not None and view["finished"]:
            break

    npc = repository.get_npc("npc_qinghe")
    assert npc is not None
    assert npc.status == "dead"

    # 玩家 B 看到同一死亡结果：死亡池可见，且无法再与此 NPC 开战
    pool = DeathService(repository).pool()
    assert "npc_qinghe" in {entry["npc_id"] for entry in pool["npcs"]}

    with pytest.raises(CombatError):
        combat.start(second, "npc_qinghe", seed=7)

    # 已故 NPC 也不再对话、不再交易：共享死亡状态对所有玩家生效
    with pytest.raises(TalkError):
        TalkService(repository, StubNarrator(), events).talk(
            second, "npc_qinghe", "在吗"
        )
    with pytest.raises(TradeError):
        TradeService(repository, inventory, events).trade(
            second, "npc_qinghe", "item_heal_pill", 1, "buy"
        )


def test_event_stream_is_shared_and_ordered(tmp_path: Path) -> None:
    repository, events, _ = _setup(tmp_path)
    second = _second(repository)
    moves = MoveService(repository, events)

    assert moves.move("player_default", 1, 0)[0] is True
    assert moves.move(second, 0, 1)[0] is True

    # 事件 id 全局单调：按游标拉取不会漏事件也不会乱序
    all_events = repository.list_events()
    ids = [event.id for event in all_events]
    assert ids == sorted(ids)
    move_events = [event for event in all_events if event.type == "player_move"]
    assert [event.payload["player_id"] for event in move_events] == [
        "player_default",
        second,
    ]

    # 可见性按玩家过滤：各自只能看到自己的私有移动，审计视图仍保留全量
    own_first = repository.list_events(player_id="player_default")
    assert [event.payload["player_id"] for event in own_first] == ["player_default"]
    own_second = repository.list_events(player_id=second)
    assert [event.payload["player_id"] for event in own_second] == [second]

    tail = repository.list_events(since=move_events[0].id, player_id=second)
    assert [event.id for event in tail] == [move_events[1].id]

    latest = repository.latest_event_id()
    assert repository.list_events(since=latest) == []
