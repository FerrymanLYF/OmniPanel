"""M3-02 事件体系测试：注册表校验、游标分页、区间回放与保留策略清理。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_move_service, get_talk_service, get_tick_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import WorldEvent
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.event_registry import UnknownEventTypeError
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.talk_service import TalkService
from app.modules.xiuxian.services.tick_service import TickService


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
    app.dependency_overrides[get_tick_service] = lambda: TickService(repo)
    app.dependency_overrides[get_move_service] = lambda: MoveService(repo)
    app.dependency_overrides[get_talk_service] = lambda: TalkService(
        repo, StubNarrator()
    )
    return TestClient(app)


def _seed_events(repo: SqliteXiuxianRepository, count: int) -> list[int]:
    ids = []
    for index in range(count):
        event = repo.add_event(
            WorldEvent(type="npc_idle", payload={"npc_id": "npc_qinghe", "seq": index})
        )
        ids.append(event.id)
    return ids


def test_unregistered_event_type_is_rejected(
    repository: SqliteXiuxianRepository,
) -> None:
    with pytest.raises(UnknownEventTypeError):
        repository.add_event(WorldEvent(type="dragon_roar", payload={}))
    assert repository.list_events() == []


def test_events_tail_returns_latest_page(
    repository: SqliteXiuxianRepository,
) -> None:
    ids = _seed_events(repository, 30)
    client = _client(repository)

    response = client.get("/api/events?tail=true&limit=10")
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == ids[-10:]

    older = client.get(f"/api/events?before={ids[-10]}&limit=10")
    assert [item["id"] for item in older.json()] == ids[-20:-10]


def test_event_pagination_cursor_is_stable(
    repository: SqliteXiuxianRepository,
) -> None:
    ids = _seed_events(repository, 120)

    page1 = repository.list_events(limit=50)
    assert [event.id for event in page1] == ids[:50]

    page2 = repository.list_events(since=page1[-1].id, limit=50)
    assert [event.id for event in page2] == ids[50:100]

    page3 = repository.list_events(since=page2[-1].id, limit=50)
    assert [event.id for event in page3] == ids[100:]

    older = repository.list_events(before=page2[0].id, limit=50)
    assert [event.id for event in older] == ids[:50]


def test_prune_events_respects_retention_policy(
    repository: SqliteXiuxianRepository,
) -> None:
    old_at = (datetime.now() - timedelta(days=10)).isoformat(timespec="seconds")
    for index in range(5):
        repository.add_event(
            WorldEvent(
                type="npc_idle",
                payload={"npc_id": "npc_shibo", "seq": index},
                created_at=old_at,
            )
        )
    _seed_events(repository, 12)

    removed = repository.prune_events(keep_days=7, keep_max=10)

    assert removed == 7  # 5 条过期 + 超量 2 条
    remaining = repository.list_events()
    assert len(remaining) == 10
    assert remaining[-1].payload["seq"] == 11

    fresh = repository.add_event(
        WorldEvent(type="npc_idle", payload={"npc_id": "npc_liuniang", "seq": 99})
    )
    assert fresh.id is not None
    assert repository.list_events(since=fresh.id - 1)[0].id == fresh.id


def test_tick_service_prune_writes_audit_event(
    repository: SqliteXiuxianRepository,
) -> None:
    _seed_events(repository, 15)
    service = TickService(repository, retention_days=7, retention_max=10)

    removed = service.prune_events()

    assert removed == 5
    events = repository.list_events()
    assert events[-1].type == "events_pruned"
    assert events[-1].payload["removed"] == 5


def test_events_endpoint_supports_limit_before_and_replay(
    repository: SqliteXiuxianRepository,
) -> None:
    ids = _seed_events(repository, 12)
    client = _client(repository)

    latest = client.get("/api/events", params={"since": 0, "limit": 5})
    assert latest.status_code == 200
    assert [item["id"] for item in latest.json()] == ids[:5]

    older = client.get(
        "/api/events", params={"since": 0, "limit": 5, "before": ids[8]}
    )
    assert [item["id"] for item in older.json()] == ids[3:8]

    assert client.get("/api/events", params={"limit": 201}).status_code == 422

    replay = client.get(
        "/api/events/replay", params={"from": ids[2], "to": ids[6]}
    )
    assert replay.status_code == 200
    body = replay.json()
    assert body["count"] == 4
    assert [item["id"] for item in body["events"]] == ids[3:7]

    assert (
        client.get("/api/events/replay", params={"from": 10, "to": 5}).status_code
        == 400
    )


def test_move_and_talk_emit_registered_events(
    repository: SqliteXiuxianRepository,
) -> None:
    MoveService(repository).move("player_default", 1, 0)
    TalkService(repository, StubNarrator()).talk(
        "player_default", "npc_qinghe", "谢谢你的帮助"
    )

    events = repository.list_events()
    types = [event.type for event in events]
    assert types == ["player_move", "talk"]
    assert events[0].payload["from"] == [1, 1]
    assert events[0].payload["to"] == [2, 1]
    assert events[1].payload["relation_delta"] == 4  # 「谢谢」与「帮助」各 +2
    assert all("tick_seq" in event.payload for event in events)
