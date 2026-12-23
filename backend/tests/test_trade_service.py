"""V3 商店内容回归：旧新手村商店清空，交易服务与接口在无商店内容下行为稳定。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_trade_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.content_loader import load_shops
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.trade_service import TradeError, TradeService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    events = EventService(repo)
    inventory = InventoryService(repo, events)
    inventory.sync_content()
    inventory.ensure_seed()
    service = TradeService(repo, inventory, events)
    service.sync_content()
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _trade_service(repo: SqliteXiuxianRepository) -> TradeService:
    events = EventService(repo)
    inventory = InventoryService(repo, events)
    inventory.sync_content()
    service = TradeService(repo, inventory, events)
    service.sync_content()
    return service


def test_v3_shops_are_empty(repository: SqliteXiuxianRepository) -> None:
    assert load_shops() == []
    service = _trade_service(repository)
    assert service.shop_view("npc_missing") is None
    view = service.shop_view("npc_suwan")
    assert view is not None
    assert view["npc_id"] == "npc_suwan"
    assert view["items"] == []


def test_trade_rejects_when_npc_has_no_shop(
    repository: SqliteXiuxianRepository,
) -> None:
    service = _trade_service(repository)
    with pytest.raises(TradeError):
        service.trade("player_default", "npc_suwan", "item_heal_pill", 1, "buy")
    with pytest.raises(TradeError):
        service.trade("player_default", "npc_suwan", "item_heal_pill", 0, "buy")
    assert service.trade("ghost", "npc_suwan", "item_heal_pill", 1, "buy") is None


def test_trade_api_contract(repository: SqliteXiuxianRepository) -> None:
    service = _trade_service(repository)
    app.dependency_overrides[get_trade_service] = lambda: service
    client = TestClient(app)

    shop = client.get("/api/shop/npc_suwan")
    assert shop.status_code == 200
    assert shop.json()["items"] == []
    assert client.get("/api/shop/npc_missing").status_code == 404

    rejected = client.post(
        "/api/trade",
        json={
            "player_id": "player_default",
            "npc_id": "npc_suwan",
            "item_id": "item_heal_pill",
            "quantity": 1,
            "direction": "buy",
        },
    )
    assert rejected.status_code == 400
