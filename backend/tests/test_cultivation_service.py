"""M4-01 修炼测试：修为累积、阈值截断、每日上限、接口契约与落库。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_cultivation_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services import cultivation_service as cultivation_module
from app.modules.xiuxian.services.cultivation_service import (
    CultivationError,
    CultivationService,
)
from app.modules.xiuxian.services.npc_service import NpcService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_train_accumulates_until_realm_threshold(
    repository: SqliteXiuxianRepository,
) -> None:
    service = CultivationService(repository)

    first = service.train("player_default")
    assert first is not None
    # base 10 + spi 50//10 + 炼气一层 order1 * 2 = 17
    assert first["gained"] == 17
    assert first["cultivation"] == 17
    assert first["required"] == 100
    assert first["can_breakthrough"] is False

    for _ in range(4):
        service.train("player_default")

    capped = service.train("player_default")
    assert capped is not None
    assert capped["cultivation"] == 100
    assert capped["gained"] == 15
    assert capped["can_breakthrough"] is True
    assert capped["progress_percent"] == 100

    with pytest.raises(CultivationError):
        service.train("player_default")

    player = repository.get_player("player_default")
    assert player is not None and player.cultivation == 100
    assert [event.type for event in repository.list_events()][-1] == "cultivate"


def test_daily_cap_is_enforced(
    repository: SqliteXiuxianRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cultivation_module,
        "load_cultivation",
        lambda: {
            "daily_cap": 20,
            "base_gain": 10,
            "spirit_divisor": 10,
            "realm_bonus": 2,
        },
    )
    service = CultivationService(repository)

    assert service.train("player_default")["gained"] == 17
    second = service.train("player_default")
    assert second["gained"] == 3
    assert second["daily_used"] == 20

    with pytest.raises(CultivationError):
        service.train("player_default")


def test_view_reports_backend_computed_fields(
    repository: SqliteXiuxianRepository,
) -> None:
    service = CultivationService(repository)

    view = service.view("player_default")
    assert view is not None
    assert view["realm"] == "炼气一层"
    assert view["next_realm"] == "炼气二层"
    assert view["daily_cap"] == 200
    assert view["is_max_realm"] is False
    assert view["progress_percent"] == 0
    assert service.view("player_unknown") is None


def test_cultivation_api_contract(repository: SqliteXiuxianRepository) -> None:
    app.dependency_overrides[get_cultivation_service] = lambda: CultivationService(
        repository
    )
    client = TestClient(app)

    fetched = client.get("/api/cultivation/player_default")
    assert fetched.status_code == 200
    assert fetched.json()["cultivation"] == 0
    assert fetched.json()["daily_used"] == 0

    trained = client.post("/api/cultivate", json={"player_id": "player_default"})
    assert trained.status_code == 200
    body = trained.json()
    assert body["gained"] == 17
    assert body["cultivation"] == 17
    assert body["daily_used"] == 17

    assert client.get("/api/cultivation/ghost").status_code == 404
    assert (
        client.post("/api/cultivate", json={"player_id": "ghost"}).status_code == 404
    )
