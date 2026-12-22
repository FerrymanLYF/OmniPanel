"""M6-04/M6-05 发布前检查：就绪探针、错误脱敏与输入边界。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_player_service, get_tick_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.tick_service import TickService


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repository = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repository).ensure_seed()
    return repository


def test_readiness_reports_version_and_counts(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    app.dependency_overrides[get_tick_service] = lambda: TickService(repository)
    client = TestClient(app)

    body = client.get("/api/ready").json()
    assert body["status"] == "ready"
    assert body["version"]
    assert body["players"] == 1
    assert body["npcs"] == 3
    assert body["llm_provider"] == "stub"
    assert body["tick_seq"] == 0
    assert client.get("/api/xiuxian/health").status_code == 200


def test_unhandled_error_is_sanitized(tmp_path: Path) -> None:
    repository = _repository(tmp_path)

    def boom():
        raise RuntimeError("secret stack detail")

    app.dependency_overrides[get_player_service] = boom
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/api/player/player_default")
    assert response.status_code == 500
    assert response.json() == {"detail": "服务器内部错误，请联系管理员"}
    assert "secret stack detail" not in response.text
    assert "RuntimeError" not in response.text


def test_input_boundaries_are_rejected(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    from app.modules.xiuxian.services.llm_narrator import StubNarrator
    from app.modules.xiuxian.services.event_service import EventService
    from app.modules.xiuxian.services.talk_service import TalkService
    from app.core.container import get_talk_service

    events = EventService(repository)
    app.dependency_overrides[get_talk_service] = lambda: TalkService(
        repository, StubNarrator(), events
    )
    client = TestClient(app)

    overlong = client.post(
        "/api/talk",
        json={
            "player_id": "player_default",
            "npc_id": "npc_qinghe",
            "message": "长" * 201,
        },
    )
    assert overlong.status_code == 422

    bad_move = client.post(
        "/api/move", json={"player_id": "player_default", "dx": 2, "dy": 0}
    )
    assert bad_move.status_code == 400

    zero_trade = client.post(
        "/api/trade",
        json={
            "player_id": "player_default",
            "npc_id": "npc_liuniang",
            "item_id": "item_heal_pill",
            "quantity": 0,
            "direction": "buy",
        },
    )
    assert zero_trade.status_code == 422

    unknown = client.get("/api/player/" + "x" * 64)
    assert unknown.status_code == 404
