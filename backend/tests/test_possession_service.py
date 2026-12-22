"""M4-05 魂穿测试：状态机推进、先到先得短锁、池外躯体拒绝与接口契约。"""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_possession_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import Player
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatService
from app.modules.xiuxian.services.content_loader import load_player
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.possession_service import (
    PossessionError,
    PossessionService,
)


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    service = NpcService(repo)
    service.ensure_seed()
    service.sync_stats()
    repo.save_player(
        Player(**load_player()).model_copy(update={"id": "player_b", "name": "外乡人"})
    )
    repo.set_state("tick_seq", "10")
    _kill(repo, "npc_qinghe")
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _kill(repository: SqliteXiuxianRepository, npc_id: str) -> None:
    combat = CombatService(repository)
    combat.start("player_default", npc_id, seed=42)
    for _ in range(40):
        view = combat.act("player_default", "attack")
        if view is not None and view["finished"]:
            return
    raise AssertionError("战斗未在预期回合内结束")


def test_enter_advance_and_remnant_is_terminal(
    repository: SqliteXiuxianRepository,
) -> None:
    service = PossessionService(repository)

    entry = service.enter("player_default", "npc_qinghe", seed=5)
    assert entry is not None
    assert entry["state"] == "takeover"
    assert entry["npc_name"] == "青禾"
    assert entry["lock_until_tick"] == 15
    assert entry["suspicion_threshold"] == 50
    assert entry["suspicion_roll"] == random.Random(5).randint(1, 100)
    assert entry["detected"] is (
        entry["suspicion_roll"] > entry["suspicion_threshold"]
    )

    assert service.advance("player_default")["state"] == "proxy"
    assert service.advance("player_default")["state"] == "remnant"

    with pytest.raises(PossessionError):
        service.advance("player_default")
    with pytest.raises(PossessionError):
        service.release("player_default")

    pole = service.view("player_default")
    assert pole is not None and pole["state"] == "remnant"

    types = [event.type for event in repository.list_events()]
    assert "possession_enter" in types and "possession_advance" in types


def test_enter_requires_death_pool(repository: SqliteXiuxianRepository) -> None:
    service = PossessionService(repository)

    with pytest.raises(PossessionError):
        service.enter("player_default", "npc_liuniang", seed=1)

    npc = repository.get_npc("npc_liuniang")
    assert npc is not None
    npc.status = "dead"
    npc.hp = 0
    npc.died_tick = 10
    npc.killer_type = "world"
    repository.save_npc(npc)

    with pytest.raises(PossessionError):
        service.enter("player_default", "npc_liuniang", seed=1)


def test_second_player_blocked_until_lock_expires(
    repository: SqliteXiuxianRepository,
) -> None:
    service = PossessionService(repository)
    service.enter("player_default", "npc_qinghe", seed=5)

    with pytest.raises(PossessionError):
        service.enter("player_b", "npc_qinghe", seed=6)

    service.release("player_default")

    with pytest.raises(PossessionError):
        service.enter("player_b", "npc_qinghe", seed=6)

    repository.set_state("tick_seq", "20")
    entry = service.enter("player_b", "npc_qinghe", seed=6)
    assert entry is not None and entry["player_id"] == "player_b"


def test_native_state_has_no_transitions(
    repository: SqliteXiuxianRepository,
) -> None:
    service = PossessionService(repository)

    with pytest.raises(PossessionError):
        service.advance("player_default")
    with pytest.raises(PossessionError):
        service.release("player_default")

    view = service.view("player_default")
    assert view is not None
    assert view["state"] == "native" and view["possession"] is None
    assert service.view("ghost") is None


def test_possession_api_contract(repository: SqliteXiuxianRepository) -> None:
    app.dependency_overrides[get_possession_service] = lambda: PossessionService(
        repository
    )
    client = TestClient(app)

    assert client.get("/api/possession/player_default").json()["state"] == "native"

    entered = client.post(
        "/api/possession/enter",
        json={"player_id": "player_default", "npc_id": "npc_qinghe"},
    )
    assert entered.status_code == 200
    assert entered.json()["state"] == "takeover"

    advanced = client.post(
        "/api/possession/advance", json={"player_id": "player_default"}
    )
    assert advanced.status_code == 200
    assert advanced.json()["state"] == "proxy"

    released = client.post(
        "/api/possession/release", json={"player_id": "player_default"}
    )
    assert released.status_code == 200
    assert released.json()["state"] == "native"
    assert len(released.json()["history"]) == 1

    assert (
        client.post(
            "/api/possession/enter",
            json={"player_id": "player_default", "npc_id": "npc_shibo"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/possession/advance", json={"player_id": "ghost"}
        ).status_code
        == 404
    )
