"""M3-04 物品与背包测试：种子幂等、使用结算落库、丢弃清理、接口契约与投影一致。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import (
    get_inventory_service,
    get_panel_projection_service,
)
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.inventory_service import (
    InventoryError,
    InventoryService,
)
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.panel_projection_service import PanelProjectionService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    service = InventoryService(repo)
    service.sync_content()
    service.ensure_seed()
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _client(repo: SqliteXiuxianRepository) -> TestClient:
    service = InventoryService(repo)
    app.dependency_overrides[get_inventory_service] = lambda: service
    app.dependency_overrides[get_panel_projection_service] = (
        lambda: PanelProjectionService(repo)
    )
    return TestClient(app)


def test_initial_inventory_seed_is_idempotent(
    repository: SqliteXiuxianRepository,
) -> None:
    service = InventoryService(repository)
    service.ensure_seed()
    service.ensure_seed()

    entries = {entry.item_id: entry.quantity for entry in repository.list_inventory("player_default")}
    assert entries == {}


def test_use_item_heals_and_persists(repository: SqliteXiuxianRepository) -> None:
    player = repository.get_player("player_default")
    assert player is not None
    player.hp = 50
    repository.save_player(player)
    service = InventoryService(repository)
    service.grant("player_default", "item_heal_pill", 2)

    result = service.use("player_default", "item_heal_pill", 1)

    assert result is not None
    assert result["hp"] == 80
    assert result["remaining"] == 1
    reloaded = repository.get_player("player_default")
    assert reloaded is not None and reloaded.hp == 80
    assert repository.get_inventory_entry("player_default", "item_heal_pill").quantity == 1


def test_use_rejects_invalid_item_and_quantity(
    repository: SqliteXiuxianRepository,
) -> None:
    service = InventoryService(repository)
    service.grant("player_default", "item_heal_pill", 2)

    with pytest.raises(InventoryError):
        service.use("player_default", "item_poison_herb", 1)
    with pytest.raises(InventoryError):
        service.use("player_default", "item_heal_pill", 5)
    with pytest.raises(InventoryError):
        service.use("player_default", "item_heal_pill", 0)
    with pytest.raises(InventoryError):
        service.grant("player_default", "item_land_deed", 2)

    assert service.use("ghost", "item_heal_pill", 1) is None


def test_drop_removes_entry_when_quantity_reaches_zero(
    repository: SqliteXiuxianRepository,
) -> None:
    service = InventoryService(repository)
    service.grant("player_default", "item_land_deed", 1)

    result = service.drop("player_default", "item_land_deed", 1)
    assert result == {"ok": True, "remaining": 0}
    assert repository.get_inventory_entry("player_default", "item_land_deed") is None

    with pytest.raises(InventoryError):
        service.drop("player_default", "item_land_deed", 1)


def test_inventory_api_contract(repository: SqliteXiuxianRepository) -> None:
    InventoryService(repository).grant("player_default", "item_heal_pill", 2)
    InventoryService(repository).grant("player_default", "item_poison_herb", 1)
    client = _client(repository)

    view = client.get("/api/inventory/player_default")
    assert view.status_code == 200
    body = view.json()
    assert body["player_id"] == "player_default"
    assert body["hp"] == 60 and body["max_hp"] == 100
    assert {item["item_id"] for item in body["items"]} == {
        "item_heal_pill",
        "item_poison_herb",
    }

    assert client.get("/api/inventory/ghost").status_code == 404

    used = client.post(
        "/api/inventory/use",
        json={"player_id": "player_default", "item_id": "item_heal_pill", "quantity": 1},
    )
    assert used.status_code == 200
    assert used.json()["remaining"] == 1

    invalid = client.post(
        "/api/inventory/use",
        json={"player_id": "player_default", "item_id": "item_poison_herb"},
    )
    assert invalid.status_code == 400

    dropped = client.post(
        "/api/inventory/drop",
        json={"player_id": "player_default", "item_id": "item_poison_herb", "quantity": 1},
    )
    assert dropped.status_code == 200
    assert dropped.json()["remaining"] == 0

    too_many = client.post(
        "/api/inventory/drop",
        json={"player_id": "player_default", "item_id": "item_heal_pill", "quantity": 9},
    )
    assert too_many.status_code == 400


def test_panel_projection_matches_inventory(
    repository: SqliteXiuxianRepository,
) -> None:
    client = _client(repository)

    panel = client.get("/api/panel/player_default").json()
    inventory = client.get("/api/inventory/player_default").json()

    assert panel["hp"] == inventory["hp"]
    assert panel["max_hp"] == inventory["max_hp"]
    assert panel["spirit_stones"] == inventory["spirit_stones"]
    assert [
        (item["item_id"], item["quantity"]) for item in panel["inventory"]
    ] == [(item["item_id"], item["quantity"]) for item in inventory["items"]]
