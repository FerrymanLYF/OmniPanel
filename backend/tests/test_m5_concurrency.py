"""M5-02 并发加固测试：WAL 生效、锁重试与双玩家并发写入不脏写。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.modules.xiuxian.models.xiuxian import Player
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.content_loader import load_player
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService


def _prepare(tmp_path: Path) -> tuple[Path, SqliteXiuxianRepository]:
    db_path = tmp_path / "world.db"
    repository = SqliteXiuxianRepository(db_path)
    NpcService(repository).ensure_seed()
    repository.save_player(
        Player(**load_player()).model_copy(update={"id": "player_b", "name": "外乡人"})
    )
    return db_path, repository


def test_wal_mode_is_enabled(tmp_path: Path) -> None:
    _, repository = _prepare(tmp_path)
    assert repository.journal_mode() == "wal"


def test_concurrent_moves_do_not_lock_or_lose_writes(tmp_path: Path) -> None:
    db_path, repository = _prepare(tmp_path)

    def worker(player_id: str, rounds: int) -> int:
        local = SqliteXiuxianRepository(db_path)
        service = MoveService(local)
        succeeded = 0
        for index in range(rounds):
            dx, dy = (1, 0) if index % 2 == 0 else (-1, 0)
            ok, _, _ = service.move(player_id, dx, dy)
            if ok:
                succeeded += 1
        return succeeded

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(worker, player_id, 10)
            for player_id in ("player_default", "player_b")
            for _ in range(2)
        ]
        results = [future.result() for future in futures]

    total_moves = sum(results)
    assert total_moves == 40

    repository = SqliteXiuxianRepository(db_path)
    move_events = [
        event for event in repository.list_events() if event.type == "player_move"
    ]
    assert len(move_events) == total_moves

    for player_id in ("player_default", "player_b"):
        player = repository.get_player(player_id)
        assert player is not None
        assert 1 <= player.x <= 2
        assert player.y == 1


def test_concurrent_trades_keep_stock_non_negative(tmp_path: Path) -> None:
    db_path, repository = _prepare(tmp_path)
    from app.modules.xiuxian.services.event_service import EventService
    from app.modules.xiuxian.services.inventory_service import InventoryService
    from app.modules.xiuxian.services.trade_service import TradeService, TradeError

    setup = SqliteXiuxianRepository(db_path)
    inventory = InventoryService(setup, EventService(setup))
    inventory.sync_content()
    inventory.ensure_seed("player_default")
    inventory.ensure_seed("player_b")
    TradeService(setup, inventory, EventService(setup)).sync_content()

    def buy(player_id: str) -> int:
        local = SqliteXiuxianRepository(db_path)
        local_inventory = InventoryService(local, EventService(local))
        service = TradeService(local, local_inventory, EventService(local))
        bought = 0
        for _ in range(10):
            try:
                service.trade(player_id, "npc_liuniang", "item_heal_pill", 1, "buy")
                bought += 1
            except TradeError:
                break
        return bought

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(buy, "player_default"), pool.submit(buy, "player_b")]
        bought = sum(future.result() for future in futures)

    final = SqliteXiuxianRepository(db_path)
    stock = final.get_shop_stock("npc_liuniang", "item_heal_pill")
    assert stock is not None
    assert stock.stock >= 0
    assert stock.stock == 10 - bought
