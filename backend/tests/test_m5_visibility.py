"""M5-04 事件可见性：公共事件全员可见，私有事件只对归属玩家可见。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_tick_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.player_service import PlayerService
from app.modules.xiuxian.services.tick_service import TickService

SECOND_NAME = "阿青"


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _setup(tmp_path: Path) -> tuple[SqliteXiuxianRepository, str, str]:
    repository = SqliteXiuxianRepository(tmp_path / "world.db")
    npcs = NpcService(repository)
    npcs.ensure_seed()
    npcs.sync_stats()
    second = PlayerService(repository).create_player(SECOND_NAME).id

    events = EventService(repository)
    moves = MoveService(repository, events)
    assert moves.move("player_default", 1, 0)[0] is True
    assert moves.move(second, 0, 1)[0] is True
    # 世界公共事件：NPC 自主移动，与具体玩家无关
    events.emit("npc_move", {"npc_id": "npc_qinghe", "to": [2, 3]})
    return repository, "player_default", second


def _client(repository: SqliteXiuxianRepository) -> TestClient:
    app.dependency_overrides[get_tick_service] = lambda: TickService(repository)
    return TestClient(app)


def test_private_events_only_visible_to_owner(tmp_path: Path) -> None:
    repository, first, second = _setup(tmp_path)
    client = _client(repository)

    first_events = client.get(f"/api/events?since=0&player_id={first}").json()
    second_events = client.get(f"/api/events?since=0&player_id={second}").json()

    first_types = [event["type"] for event in first_events]
    second_types = [event["type"] for event in second_events]
    assert first_types.count("player_move") == 1
    assert second_types.count("player_move") == 1
    assert "npc_move" in first_types and "npc_move" in second_types
    assert len(first_events) == 2 and len(second_events) == 2

    # 越权校验：A 的私有事件不在 B 的列表里，反之亦然
    first_ids = {event["id"] for event in first_events}
    second_ids = {event["id"] for event in second_events}
    assert first_ids & second_ids == {
        event["id"] for event in first_events if event["type"] == "npc_move"
    }

    scopes = {event["type"]: event["scope"] for event in first_events}
    assert scopes == {"player_move": "private", "npc_move": "public"}
    owners = {
        event["type"]: event.get("owner_player_id") for event in first_events
    }
    assert owners["player_move"] == first
    assert owners["npc_move"] is None


def test_unfiltered_events_keep_full_audit_trail(tmp_path: Path) -> None:
    repository, first, second = _setup(tmp_path)
    client = _client(repository)

    all_events = client.get("/api/events?since=0").json()
    moves = [event for event in all_events if event["type"] == "player_move"]
    assert {event["owner_player_id"] for event in moves} == {first, second}

    # 审计回放不受可见性影响，仍能看到双方私有事件
    replay = client.get("/api/events/replay?from=0&limit=50").json()
    assert len(replay["events"]) == len(all_events)


def test_tail_respects_visibility_filter(tmp_path: Path) -> None:
    repository, first, second = _setup(tmp_path)
    client = _client(repository)

    tail = client.get(f"/api/events?tail=true&limit=50&player_id={second}").json()
    assert [event["type"] for event in tail] == ["player_move", "npc_move"]
    assert all(
        event["scope"] == "public" or event["owner_player_id"] == second
        for event in tail
    )

    incremental = client.get(
        f"/api/events?since={tail[-1]['id']}&player_id={second}"
    ).json()
    assert incremental == []


def test_event_visibility_is_stored_on_write(tmp_path: Path) -> None:
    repository, first, second = _setup(tmp_path)

    dialog = repository.list_events()
    assert [event.id for event in dialog] == sorted(event.id for event in dialog)
    private_events = [event for event in dialog if event.scope == "private"]
    assert all(event.owner_player_id in {first, second} for event in private_events)
    public_events = [event for event in dialog if event.scope == "public"]
    assert all(event.owner_player_id is None for event in public_events)
