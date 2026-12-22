"""M3-05 交易事务测试：买卖赠送结算、余额与库存不下溢、异常整体回滚、接口契约。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_trade_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.trade_service import TradeError, TradeService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    inventory = InventoryService(repo)
    inventory.sync_content()
    inventory.ensure_seed()
    trade = TradeService(repo, inventory)
    trade.sync_content()
    return repo


def _trade_service(repo: SqliteXiuxianRepository) -> TradeService:
    return TradeService(repo, InventoryService(repo))


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_buy_deducts_stones_and_stock(
    repository: SqliteXiuxianRepository,
) -> None:
    result = _trade_service(repository).trade(
        "player_default", "npc_liuniang", "item_heal_pill", 1, "buy"
    )

    assert result is not None
    assert result["spirit_stones"] == 85
    assert result["stock"] == 9
    assert result["inventory_quantity"] == 3

    player = repository.get_player("player_default")
    assert player is not None and player.spirit_stones == 85
    assert repository.get_inventory_entry("player_default", "item_heal_pill").quantity == 3
    assert repository.list_shop_stock("npc_liuniang")[0].stock == 9
    assert repository.list_events()[-1].type == "trade"


def test_buy_rejects_when_stones_or_stock_not_enough(
    repository: SqliteXiuxianRepository,
) -> None:
    player = repository.get_player("player_default")
    assert player is not None
    player.spirit_stones = 0
    repository.save_player(player)

    with pytest.raises(TradeError):
        _trade_service(repository).trade(
            "player_default", "npc_liuniang", "item_heal_pill", 1, "buy"
        )

    player.spirit_stones = 1000
    repository.save_player(player)
    stock = repository.get_shop_stock("npc_liuniang", "item_heal_pill")
    assert stock is not None
    stock.stock = 0
    repository.save_shop_stock(stock)

    with pytest.raises(TradeError):
        _trade_service(repository).trade(
            "player_default", "npc_liuniang", "item_heal_pill", 1, "buy"
        )
    assert repository.get_inventory_entry("player_default", "item_heal_pill").quantity == 2


def test_sell_and_gift_update_state(repository: SqliteXiuxianRepository) -> None:
    service = _trade_service(repository)

    sold = service.trade(
        "player_default", "npc_liuniang", "item_spirit_herb", 1, "sell"
    )
    assert sold is not None
    assert sold["spirit_stones"] == 102  # 100 + 5 // 2
    assert repository.get_inventory_entry("player_default", "item_spirit_herb") is None
    assert repository.get_shop_stock("npc_liuniang", "item_spirit_herb").stock == 21

    gifted = service.trade(
        "player_default", "npc_qinghe", "item_heal_pill", 1, "gift"
    )
    assert gifted is not None
    assert gifted["inventory_quantity"] == 1
    assert repository.get_relation("player_default", "npc_qinghe").value == 52


def test_trade_rolls_back_on_failure(
    repository: SqliteXiuxianRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _trade_service(repository)

    def _boom(entry) -> None:
        raise RuntimeError("模拟写库存失败")

    monkeypatch.setattr(repository, "save_shop_stock", _boom)

    with pytest.raises(RuntimeError):
        service.trade(
            "player_default", "npc_liuniang", "item_heal_pill", 1, "buy"
        )

    player = repository.get_player("player_default")
    assert player is not None and player.spirit_stones == 100
    assert repository.get_inventory_entry("player_default", "item_heal_pill").quantity == 2
    assert repository.get_shop_stock("npc_liuniang", "item_heal_pill").stock == 10
    assert repository.list_events() == []


def test_trade_api_contract(repository: SqliteXiuxianRepository) -> None:
    app.dependency_overrides[get_trade_service] = lambda: _trade_service(repository)
    client = TestClient(app)

    shop = client.get("/api/shop/npc_liuniang")
    assert shop.status_code == 200
    body = shop.json()
    assert body["npc_id"] == "npc_liuniang"
    assert len(body["items"]) == 2
    assert {"item_id", "name", "kind", "description", "price", "stock"} <= set(
        body["items"][0]
    )

    assert client.get("/api/shop/npc_unknown").status_code == 404

    bought = client.post(
        "/api/trade",
        json={
            "player_id": "player_default",
            "npc_id": "npc_liuniang",
            "item_id": "item_heal_pill",
            "quantity": 2,
            "direction": "buy",
        },
    )
    assert bought.status_code == 200
    assert bought.json()["spirit_stones"] == 70
    assert bought.json()["inventory_quantity"] == 4

    assert (
        client.post(
            "/api/trade",
            json={
                "player_id": "player_default",
                "npc_id": "npc_liuniang",
                "item_id": "item_heal_pill",
                "quantity": 1,
                "direction": "steal",
            },
        ).status_code
        == 422
    )

    assert (
        client.post(
            "/api/trade",
            json={
                "player_id": "player_default",
                "npc_id": "npc_liuniang",
                "item_id": "item_spirit_herb",
                "quantity": 9,
                "direction": "sell",
            },
        ).status_code
        == 400
    )
