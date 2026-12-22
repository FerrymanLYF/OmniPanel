"""M5-01 多玩家接入测试：创建、列表、隔离与未知玩家 404。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_inventory_service, get_player_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.player_service import PlayerError, PlayerService
from app.modules.xiuxian.services.talk_service import TalkService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_create_player_uses_content_template(
    repository: SqliteXiuxianRepository,
) -> None:
    service = PlayerService(repository)
    summary = service.create_player()

    assert summary.id.startswith("player_")
    assert summary.name == "散修2"
    assert (summary.x, summary.y) == (1, 1)
    assert summary.realm == "炼气一层"
    assert summary.hp == 100 and summary.max_hp == 100

    created = repository.get_player(summary.id)
    assert created is not None
    assert created.cultivation == 0

    with pytest.raises(PlayerError):
        service.create_player(summary.name)


def test_players_are_isolated(repository: SqliteXiuxianRepository) -> None:
    events = EventService(repository)
    inventory = InventoryService(repository, events)
    inventory.sync_content()
    players = PlayerService(repository)
    second = players.create_player("外乡人")
    inventory.ensure_seed(second.id)
    talk = TalkService(repository, StubNarrator(), events)
    moves = MoveService(repository, events)

    talk.talk(second.id, "npc_qinghe", "多谢指点")

    first_relation = repository.get_relation("player_default", "npc_qinghe")
    second_relation = repository.get_relation(second.id, "npc_qinghe")
    assert second_relation.value > 50
    assert first_relation.value == 50

    ok, _, _ = moves.move(second.id, 1, 0)
    assert ok is True
    first = repository.get_player("player_default")
    assert first is not None and (first.x, first.y) == (1, 1)

    items = repository.list_inventory(second.id)
    assert {entry.item_id for entry in items} == {
        "item_heal_pill",
        "item_spirit_herb",
        "item_jade_token",
    }


def test_players_api_contract(repository: SqliteXiuxianRepository) -> None:
    def _players() -> PlayerService:
        return PlayerService(repository)

    def _inventory() -> InventoryService:
        service = InventoryService(repository, EventService(repository))
        service.sync_content()
        return service

    app.dependency_overrides[get_player_service] = _players
    app.dependency_overrides[get_inventory_service] = _inventory
    client = TestClient(app)

    listed = client.get("/api/players")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == ["player_default"]
    assert set(listed.json()[0]) == {
        "id",
        "name",
        "realm",
        "x",
        "y",
        "hp",
        "max_hp",
    }

    created = client.post("/api/players", json={"name": "阿青"})
    assert created.status_code == 200
    body = created.json()
    assert body["name"] == "阿青"

    view = client.get(f"/api/player/{body['id']}")
    assert view.status_code == 200
    assert view.json()["name"] == "阿青"

    inventory = client.get(f"/api/inventory/{body['id']}")
    assert inventory.status_code == 200
    assert len(inventory.json()["items"]) == 3

    duplicate = client.post("/api/players", json={"name": "阿青"})
    assert duplicate.status_code == 400

    assert client.get("/api/player/player_unknown").status_code == 404
    assert client.get("/api/players").json()[-1]["id"] == body["id"]
