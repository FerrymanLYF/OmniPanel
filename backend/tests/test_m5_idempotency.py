"""M5-05 幂等与限流：重复提交只执行一次，超限请求被限流并写日志。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.container import (
    get_idempotency_service,
    get_move_service,
    get_player_service,
    get_talk_service,
)
from app.core.rate_limit import RateLimiter, RateLimitMiddleware
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.idempotency_service import IdempotencyService
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.player_service import PlayerService
from app.modules.xiuxian.services.talk_service import TalkService

KEY = "op-0f8f1c2e-1111-4222-8333-abcdefabcdef"


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repository = SqliteXiuxianRepository(tmp_path / "world.db")
    npcs = NpcService(repository)
    npcs.ensure_seed()
    npcs.sync_stats()
    return repository


def _client(repository: SqliteXiuxianRepository) -> TestClient:
    events = EventService(repository)
    app.dependency_overrides[get_move_service] = lambda: MoveService(repository, events)
    app.dependency_overrides[get_talk_service] = lambda: TalkService(
        repository, StubNarrator(), events
    )
    app.dependency_overrides[get_idempotency_service] = lambda: IdempotencyService(
        repository
    )
    app.dependency_overrides[get_player_service] = lambda: PlayerService(repository)
    return TestClient(app)


def test_move_is_idempotent_with_same_key(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    client = _client(repository)
    headers = {"Idempotency-Key": KEY}

    first = client.post(
        "/api/move", json={"player_id": "player_default", "dx": 1, "dy": 0}, headers=headers
    )
    second = client.post(
        "/api/move", json={"player_id": "player_default", "dx": 1, "dy": 0}, headers=headers
    )

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    player = repository.get_player("player_default")
    assert player is not None and player.x == 2
    move_events = [e for e in repository.list_events() if e.type == "player_move"]
    assert len(move_events) == 1


def test_talk_does_not_repeat_relation_or_event(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    client = _client(repository)
    headers = {"Idempotency-Key": KEY}
    payload = {
        "player_id": "player_default",
        "npc_id": "npc_qinghe",
        "message": "多谢指点",
    }

    first = client.post("/api/talk", json=payload, headers=headers)
    second = client.post("/api/talk", json=payload, headers=headers)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert len(repository.list_dialogues("player_default", "npc_qinghe")) == 1
    relation = repository.get_relation("player_default", "npc_qinghe")
    assert relation.value == 52
    talk_events = [e for e in repository.list_events() if e.type == "talk"]
    assert len(talk_events) == 1


def test_key_cannot_be_reused_by_another_player(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    second = PlayerService(repository).create_player("阿青")
    client = _client(repository)
    headers = {"Idempotency-Key": KEY}

    assert (
        client.post(
            "/api/move",
            json={"player_id": "player_default", "dx": 1, "dy": 0},
            headers=headers,
        ).status_code
        == 200
    )
    stolen = client.post(
        "/api/move", json={"player_id": second.id, "dx": 1, "dy": 0}, headers=headers
    )
    assert stolen.status_code == 409

    # 越权请求未产生副作用：第二个玩家仍在出生点
    player = repository.get_player(second.id)
    assert player is not None and (player.x, player.y) == (1, 1)


def test_invalid_idempotency_key_is_rejected(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    client = _client(repository)
    payload = {"player_id": "player_default", "dx": 1, "dy": 0}

    too_long = client.post("/api/move", json=payload, headers={"Idempotency-Key": "k" * 65})
    assert too_long.status_code == 400

    bad_chars = client.post(
        "/api/move", json=payload, headers={"Idempotency-Key": "has space"}
    )
    assert bad_chars.status_code == 400

    player = repository.get_player("player_default")
    assert player is not None and player.x == 1


def test_rate_limiter_window_recovers() -> None:
    limiter = RateLimiter(max_requests=2, window_seconds=10)

    assert limiter.allow("1.2.3.4", now=100.0)[0] is True
    assert limiter.allow("1.2.3.4", now=101.0)[0] is True
    allowed, retry_after = limiter.allow("1.2.3.4", now=102.0)
    assert allowed is False
    assert retry_after == pytest.approx(8.0)

    assert limiter.allow("1.2.3.4", now=111.0)[0] is True
    # 其他客户端不受影响
    assert limiter.allow("5.6.7.8", now=111.0)[0] is True


def test_rate_limit_middleware_returns_429() -> None:
    limited = FastAPI()

    @limited.post("/api/write")
    def write() -> dict:
        return {"ok": True}

    @limited.get("/api/read")
    def read() -> dict:
        return {"ok": True}

    @limited.get("/api/xiuxian/health")
    def health() -> dict:
        return {"status": "ok"}

    limited.add_middleware(RateLimitMiddleware, max_requests=2, window_seconds=60)
    client = TestClient(limited)

    assert client.post("/api/write").status_code == 200
    assert client.post("/api/write").status_code == 200
    blocked = client.post("/api/write")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"]
    assert blocked.json()["detail"] == "请求过于频繁，请稍后再试"

    # 只读轮询是高频安全请求，不计入写接口限流
    for _ in range(5):
        assert client.get("/api/read").status_code == 200
    assert client.get("/api/xiuxian/health").status_code == 200
