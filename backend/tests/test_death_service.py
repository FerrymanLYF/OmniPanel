"""M4-04 死亡池测试：击杀来源、世界日窗口、tick 跳过死亡 NPC 与接口契约。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_death_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatService
from app.modules.xiuxian.services.death_service import DeathService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.tick_service import TickService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    service = NpcService(repo)
    service.ensure_seed()
    service.sync_stats()
    repo.set_state("tick_seq", "10")
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _kill(repository: SqliteXiuxianRepository, npc_id: str = "npc_qinghe") -> None:
    combat = CombatService(repository)
    combat.start("player_default", npc_id, seed=42)
    for _ in range(40):
        view = combat.act("player_default", "attack")
        if view is not None and view["finished"]:
            return
    raise AssertionError("战斗未在预期回合内结束")


def test_pool_contains_player_kill(repository: SqliteXiuxianRepository) -> None:
    _kill(repository)

    pool = DeathService(repository).pool()
    assert [entry["npc_id"] for entry in pool["npcs"]] == ["npc_qinghe"]
    entry = pool["npcs"][0]
    assert entry["killer_type"] == "player"
    assert entry["killer_id"] == "player_default"
    assert entry["died_tick"] == 10
    assert entry["age_ticks"] == 0
    assert pool["world_day_ticks"] == 120 and pool["window_days"] == 3


def test_pool_window_expires_by_world_day(
    repository: SqliteXiuxianRepository,
) -> None:
    _kill(repository)
    service = DeathService(repository)

    repository.set_state("tick_seq", str(10 + 3 * 120))
    assert len(service.pool()["npcs"]) == 1

    repository.set_state("tick_seq", str(10 + 3 * 120 + 1))
    assert service.pool()["npcs"] == []

    repository.set_state("tick_seq", str(10 + 120))
    assert len(service.pool(within_days=1)["npcs"]) == 1

    repository.set_state("tick_seq", str(10 + 121))
    assert service.pool(within_days=1)["npcs"] == []


def test_non_player_kills_are_excluded(repository: SqliteXiuxianRepository) -> None:
    npc = repository.get_npc("npc_liuniang")
    assert npc is not None
    npc.status = "dead"
    npc.hp = 0
    npc.died_tick = 10
    npc.killer_type = "world"
    npc.killer_id = None
    repository.save_npc(npc)

    assert DeathService(repository).pool()["npcs"] == []


def test_tick_skips_dead_npc(repository: SqliteXiuxianRepository) -> None:
    _kill(repository)

    events = TickService(repository).run_tick()
    npc_ids = [event.payload.get("npc_id") for event in events]
    assert "npc_qinghe" not in npc_ids
    assert len(events) == 2


def test_death_pool_api_contract(repository: SqliteXiuxianRepository) -> None:
    _kill(repository)
    app.dependency_overrides[get_death_service] = lambda: DeathService(repository)
    client = TestClient(app)

    response = client.get("/api/dead-npcs")
    assert response.status_code == 200
    body = response.json()
    assert body["npcs"][0]["npc_id"] == "npc_qinghe"
    assert body["npcs"][0]["died_day"] == 0

    narrowed = client.get("/api/dead-npcs?within_days=1")
    assert narrowed.status_code == 200
    assert narrowed.json()["window_days"] == 1
