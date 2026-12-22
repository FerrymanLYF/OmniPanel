"""M4-01/M4-02 修炼与突破测试：修为累积、每日上限、突破概率、种子审计与金手指。"""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_cultivation_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services import cultivation_service as cultivation_module
from app.modules.xiuxian.services.content_loader import load_cultivation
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


def _set_cultivation(
    repository: SqliteXiuxianRepository, value: int = 100
) -> None:
    player = repository.get_player("player_default")
    assert player is not None
    player.cultivation = value
    repository.save_player(player)


def _chance() -> int:
    """炼气一层、luk=50 时的突破概率（与服务端公式一致）。"""
    config = load_cultivation()
    return config["breakthrough_base_chance"] + 50 // config[
        "breakthrough_luck_divisor"
    ]


def _seed_for(roll_matches, need_second: bool = False) -> int:
    """找到满足给定掷点条件的种子，复刻服务端 rng 消费顺序。"""
    chance = _chance()
    for seed in range(1, 200000):
        rng = random.Random(seed)
        roll = rng.randint(1, 100)
        if not roll_matches(roll, chance):
            continue
        if need_second:
            second = rng.randint(1, 100)
            if second > load_cultivation()["golden_finger_chance"]:
                continue
        return seed
    raise AssertionError("未找到满足条件的种子")


def test_breakthrough_success_advances_realm(
    repository: SqliteXiuxianRepository,
) -> None:
    _set_cultivation(repository, 100)
    seed = _seed_for(lambda roll, chance: roll <= chance)

    result = CultivationService(repository).breakthrough("player_default", seed=seed)
    assert result is not None
    assert result["success"] is True
    assert result["from_realm"] == "炼气一层"
    assert result["realm"] == "炼气二层"
    assert result["cultivation"] == 0
    assert result["chance"] == _chance()
    assert result["roll"] <= result["chance"]

    player = repository.get_player("player_default")
    assert player is not None and player.realm == "炼气二层"
    records = repository.list_breakthrough_records("player_default")
    assert records[0]["seed"] == seed and records[0]["success"] is True


def test_breakthrough_failure_penalizes_cultivation(
    repository: SqliteXiuxianRepository,
) -> None:
    _set_cultivation(repository, 100)
    seed = _seed_for(lambda roll, chance: roll > chance)

    result = CultivationService(repository).breakthrough("player_default", seed=seed)
    assert result is not None
    assert result["success"] is False
    assert result["realm"] == "炼气一层"
    assert result["penalty"] == 20
    assert result["cultivation"] == 80
    assert "breakthrough_fail" in [e.type for e in repository.list_events()]


def test_golden_finger_is_awarded_and_recorded(
    repository: SqliteXiuxianRepository,
) -> None:
    _set_cultivation(repository, 100)
    seed = _seed_for(lambda roll, chance: roll <= chance, need_second=True)

    result = CultivationService(repository).breakthrough("player_default", seed=seed)
    assert result is not None
    assert result["golden_finger"] in load_cultivation()["golden_fingers"]
    assert repository.list_golden_fingers("player_default") == [
        result["golden_finger"]
    ]
    assert "golden_finger" in [e.type for e in repository.list_events()]
    assert result["golden_fingers"] == [result["golden_finger"]]


def test_breakthrough_requires_enough_cultivation(
    repository: SqliteXiuxianRepository,
) -> None:
    with pytest.raises(CultivationError):
        CultivationService(repository).breakthrough("player_default", seed=1)


def test_breakthrough_api_contract(repository: SqliteXiuxianRepository) -> None:
    _set_cultivation(repository, 100)
    app.dependency_overrides[get_cultivation_service] = lambda: CultivationService(
        repository
    )
    client = TestClient(app)

    response = client.post("/api/breakthrough", json={"player_id": "player_default"})
    assert response.status_code == 200
    body = response.json()
    assert body["seed"] > 0 and body["record_id"] > 0
    assert body["roll"] >= 1 and 5 <= body["chance"] <= 95
    assert body["golden_finger"] is None or body["success"] is True

    view = client.get("/api/cultivation/player_default").json()
    if body["success"]:
        assert body["realm"] == "炼气二层"
        assert view["realm"] == "炼气二层"
        assert view["required"] == 250
    else:
        assert body["realm"] == "炼气一层"
        assert body["penalty"] == 20
        assert view["realm"] == "炼气一层"

    assert (
        client.post("/api/breakthrough", json={"player_id": "ghost"}).status_code
        == 404
    )
