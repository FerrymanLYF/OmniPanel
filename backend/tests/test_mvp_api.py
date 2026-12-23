"""MVP 接口契约测试：玩家聚合、网格移动、面板投影与玩家种子幂等。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import (
    get_move_service,
    get_panel_projection_service,
    get_player_service,
)
from app.main import app
from app.modules.xiuxian.models.xiuxian import Player
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.move_service import (
    MoveService,
    blocked_cells,
    grid_size,
)
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.panel_projection_service import PanelProjectionService
from app.modules.xiuxian.services.player_service import PlayerService
from app.modules.xiuxian.services.trade_service import TradeService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _client(repo: SqliteXiuxianRepository) -> TestClient:
    app.dependency_overrides[get_player_service] = lambda: PlayerService(repo)
    app.dependency_overrides[get_move_service] = lambda: MoveService(repo)
    app.dependency_overrides[get_panel_projection_service] = (
        lambda: PanelProjectionService(repo)
    )
    return TestClient(app)


def test_player_seed_is_idempotent(repository: SqliteXiuxianRepository) -> None:
    service = NpcService(repository)
    service.ensure_seed()
    service.ensure_seed()

    player = repository.get_player("player_default")
    assert player is not None
    assert (player.name, player.x, player.y) == ("陈平", 1, 1)
    assert len(repository.list_npcs()) == 5


def test_player_seed_does_not_overwrite_moved_player(
    repository: SqliteXiuxianRepository,
) -> None:
    moved = repository.get_player("player_default")
    assert moved is not None
    moved.x, moved.y = 4, 4
    repository.save_player(moved)

    NpcService(repository).ensure_seed()

    reloaded = repository.get_player("player_default")
    assert reloaded is not None
    assert (reloaded.x, reloaded.y) == (4, 4)


def test_get_player_view_contract(repository: SqliteXiuxianRepository) -> None:
    client = _client(repository)

    response = client.get("/api/player/player_default")
    assert response.status_code == 200
    body = response.json()

    assert body["id"] == "player_default"
    width, height = grid_size()
    assert body["map"]["width"] == width
    assert body["map"]["height"] == height
    assert len(body["map"]["blocked"]) == len(blocked_cells())
    assert isinstance(body["nearby_npcs"], list)
    for npc in body["nearby_npcs"]:
        assert {"id", "name", "role", "x", "y", "current_goal", "relation"} <= set(npc)
        assert {"npc_id", "value", "attitude"} <= set(npc["relation"])

    assert client.get("/api/player/ghost").status_code == 404


def test_nearby_npcs_mark_shop(repository: SqliteXiuxianRepository) -> None:
    TradeService(repository, InventoryService(repository)).sync_content()
    client = _client(repository)

    body = client.get("/api/player/player_default").json()
    shops = {npc["id"]: npc["has_shop"] for npc in body["nearby_npcs"]}
    assert shops == {
        "npc_suwan": False,
        "npc_zhaotu": False,
        "npc_shibo": False,
        "npc_zhaoda": False,
        "npc_zhaoer": False,
    }


def test_move_legal_and_blocked_cases(repository: SqliteXiuxianRepository) -> None:
    client = _client(repository)

    ok = client.post(
        "/api/move", json={"player_id": "player_default", "dx": 1, "dy": 0}
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["ok"] is True and body["blocked"] is False
    assert (body["x"], body["y"]) == (2, 1)
    assert (repository.get_player("player_default").x, repository.get_player("player_default").y) == (2, 1)

    blocked = client.post(
        "/api/move", json={"player_id": "player_default", "dx": 1, "dy": 1}
    )
    assert blocked.status_code == 400

    repository.save_player(Player(id="player_default", name="林越", x=2, y=2))
    hit_block = client.post(
        "/api/move", json={"player_id": "player_default", "dx": 1, "dy": 0}
    )
    assert hit_block.status_code == 200
    assert hit_block.json()["blocked"] is True
    assert (hit_block.json()["x"], hit_block.json()["y"]) == (2, 2)

    repository.save_player(Player(id="player_default", name="林越", x=0, y=0))
    edge = client.post(
        "/api/move", json={"player_id": "player_default", "dx": 0, "dy": -1}
    )
    assert edge.status_code == 200
    assert edge.json()["blocked"] is True

    unknown = client.post("/api/move", json={"player_id": "ghost", "dx": 1, "dy": 0})
    assert unknown.status_code == 404


def test_panel_projection_matches_player_state(
    repository: SqliteXiuxianRepository,
) -> None:
    client = _client(repository)

    panel = client.get("/api/panel/player_default")
    assert panel.status_code == 200
    body = panel.json()
    player = client.get("/api/player/player_default").json()

    assert body["player_id"] == player["id"]
    assert (body["x"], body["y"]) == (player["x"], player["y"])
    assert body["realm"] == player["realm"]
    assert body["stats"] == player["stats"]
    assert body["task_progress"] == player["task_progress"]
    assert len(body["relations"]) == 5
    for relation in body["relations"]:
        assert {"npc_id", "value", "attitude"} == set(relation)
        assert 0 <= relation["value"] <= 100

    assert client.get("/api/panel/ghost").status_code == 404
