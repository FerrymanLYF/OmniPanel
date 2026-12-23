"""世界节拍联调：单次 tick 驱动 NPC 活动并产出可增量读取的事件。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.container import get_tick_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.tick_service import TickService, direction_for_goal


def _repo(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


def test_direction_for_goal_rules() -> None:
    assert direction_for_goal("沿村口巡逻") == (0, 1)
    assert direction_for_goal("守着丹炉等开炉") == (0, -1)
    assert direction_for_goal("清点今日采药收成") == (1, 0)
    assert direction_for_goal("") == (0, 1)


def test_single_tick_updates_npcs_and_creates_events(tmp_path: Path) -> None:
    repository = _repo(tmp_path)
    before = {npc.id: (npc.x, npc.y) for npc in repository.list_npcs()}

    events = TickService(repository).run_tick()

    assert len(events) == 5
    assert all(event.id is not None for event in events)
    assert {event.type for event in events} <= {"npc_move", "npc_idle"}
    assert all("npc_id" in event.payload for event in events)

    after = {npc.id: (npc.x, npc.y) for npc in repository.list_npcs()}
    assert any(before[npc_id] != after[npc_id] for npc_id in before)


def test_event_cursor_is_incremental_and_not_repeated(tmp_path: Path) -> None:
    repository = _repo(tmp_path)
    service = TickService(repository)

    service.run_tick()
    first_batch = service.list_events(since=0)
    assert len(first_batch) == 5

    cursor = first_batch[-1].id
    assert service.list_events(since=cursor) == []

    service.run_tick()
    second_batch = service.list_events(since=cursor)
    assert len(second_batch) == 5
    assert all(event.id > cursor for event in second_batch)

    assert service.list_events(since=second_batch[-1].id) == []


def test_events_api_returns_sorted_payloads(tmp_path: Path) -> None:
    repository = _repo(tmp_path)
    service = TickService(repository)
    app.dependency_overrides[get_tick_service] = lambda: service
    try:
        client = TestClient(app)
        assert client.get("/api/events").json() == []

        service.run_tick()
        response = client.get("/api/events?since=0")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 5
        assert [item["id"] for item in body] == sorted(item["id"] for item in body)
        assert {"id", "type", "payload", "created_at"} <= set(body[0])
        assert body[0]["created_at"]

        cursor = body[-1]["id"]
        assert client.get(f"/api/events?since={cursor}").json() == []

        invalid = client.get("/api/events?since=-1")
        assert invalid.status_code == 400
    finally:
        app.dependency_overrides.clear()
