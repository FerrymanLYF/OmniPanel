"""M4-03 战斗测试：回合结算、确定性掷点、脱身、死亡落库与接口契约。"""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_combat_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatError, CombatService
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    service = NpcService(repo)
    service.ensure_seed()
    service.sync_stats()
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_start_combat_records_seed_and_hp(
    repository: SqliteXiuxianRepository,
) -> None:
    service = CombatService(repository)
    view = service.start("player_default", "npc_suwan", seed=42)

    assert view is not None
    assert view["status"] == "active"
    assert view["npc_name"] == "苏晚"
    assert (view["player_hp"], view["npc_hp"]) == (60, 40)
    assert view["seed"] == 42
    assert view["log"] == [] and view["narrative"] == []
    assert [event.type for event in repository.list_events()] == ["combat_start"]

    with pytest.raises(CombatError):
        service.start("player_default", "npc_suwan", seed=43)


def test_movement_blocked_during_combat(
    repository: SqliteXiuxianRepository,
) -> None:
    combat = CombatService(repository)
    combat.start("player_default", "npc_suwan", seed=42)

    ok, _, reason = MoveService(repository).move("player_default", 1, 0)
    assert ok is False
    assert reason == "战斗中无法移动"

    for _ in range(30):
        view = combat.act("player_default", "attack")
        if view is not None and view["finished"]:
            break

    ok, _, _ = MoveService(repository).move("player_default", 1, 0)
    assert ok is True


def test_attack_until_player_wins_and_npc_dies(
    repository: SqliteXiuxianRepository,
) -> None:
    service = CombatService(repository)
    service.start("player_default", "npc_suwan", seed=42)

    view = None
    for _ in range(30):
        view = service.act("player_default", "attack")
        assert view is not None
        if view["finished"]:
            break

    assert view is not None
    assert view["status"] == "player_win"
    assert view["npc_hp"] == 0
    assert view["log"] and view["narrative"]
    assert all("damage" in entry for entry in view["log"] if entry["action"] == "attack")

    npc = repository.get_npc("npc_suwan")
    assert npc is not None
    assert npc.status == "dead"
    assert npc.killer_type == "player" and npc.killer_id == "player_default"
    assert npc.hp == 0

    types = [event.type for event in repository.list_events()]
    assert "npc_death" in types and "combat_end" in types
    assert service.current("player_default") == {
        "player_id": "player_default",
        "combat": None,
    }

    with pytest.raises(CombatError):
        service.start("player_default", "npc_suwan", seed=44)


def test_defend_never_increases_damage_taken(
    repository: SqliteXiuxianRepository, tmp_path: Path
) -> None:
    attacker_repo = SqliteXiuxianRepository(tmp_path / "attacker.db")
    NpcService(attacker_repo).ensure_seed()

    defender = CombatService(repository)
    defender.start("player_default", "npc_shibo", seed=7)
    defended = defender.act("player_default", "defend")

    attacker = CombatService(attacker_repo)
    attacker.start("player_default", "npc_shibo", seed=7)
    attacked = attacker.act("player_default", "attack")

    assert defended is not None and attacked is not None
    assert defended["player_hp"] >= attacked["player_hp"]


def test_flee_can_end_combat(
    repository: SqliteXiuxianRepository,
) -> None:
    seed = next(
        seed
        for seed in range(1, 5000)
        if random.Random(f"{seed}:1:flee").randint(1, 100) <= 58
    )
    service = CombatService(repository)
    service.start("player_default", "npc_shibo", seed=seed)

    view = service.act("player_default", "flee")
    assert view is not None
    assert view["status"] == "fled"
    assert view["finished"] is True
    assert repository.get_npc("npc_shibo").status == "alive"

    with pytest.raises(CombatError):
        service.act("player_default", "attack")


def test_player_death_sets_dead_condition(
    repository: SqliteXiuxianRepository,
) -> None:
    player = repository.get_player("player_default")
    assert player is not None
    player.hp = 5
    repository.save_player(player)

    service = CombatService(repository)
    service.start("player_default", "npc_shibo", seed=11)
    view = None
    for _ in range(20):
        view = service.act("player_default", "attack")
        assert view is not None
        if view["finished"]:
            break

    assert view is not None
    assert view["status"] == "npc_win"
    assert view["player_hp"] == 0

    player = repository.get_player("player_default")
    assert player is not None
    assert any(item.get("type") == "dead" for item in player.conditions)
    assert "player_death" in [event.type for event in repository.list_events()]

    # 身死后不能再移动（战斗结束也不解除）
    ok, _, reason = MoveService(repository).move("player_default", 1, 0)
    assert ok is False
    assert reason == "你已身死，无法移动"
    still = repository.get_player("player_default")
    assert still is not None and (still.x, still.y) == (1, 1)


def test_v3_modifiers_boost_damage_and_persist_in_events_and_view(
    repository: SqliteXiuxianRepository, tmp_path: Path
) -> None:
    baseline_service = CombatService(repository)
    baseline_service.start("player_default", "npc_zhaotu", seed=42)
    baseline = baseline_service.act("player_default", "attack")
    assert baseline is not None
    baseline_damage = baseline["log"][0]["damage"]

    mod_repo = SqliteXiuxianRepository(tmp_path / "mod_combat.db")
    NpcService(mod_repo).ensure_seed()
    NpcService(mod_repo).sync_stats()
    modified_service = CombatService(mod_repo)
    started = modified_service.start(
        "player_default",
        "npc_zhaotu",
        seed=42,
        modifiers={
            "soul_sync": 72,
            "soul_bonus": 4,
            "soul_coop": False,
            "rib_wound": True,
            "kitchen_knife": True,
        },
        witness={"location": "village_entrance", "weight": 1.5, "multiplier": 1.5},
        story_context={"stage": "debt_collection", "location": "村口"},
    )
    assert started is not None
    assert started["modifiers"]["kitchen_knife"] is True
    assert started["witness"]["multiplier"] == 1.5
    start_event = [
        event for event in mod_repo.list_events() if event.type == "combat_start"
    ][-1]
    assert start_event.payload["modifiers"]["rib_wound"] is True
    assert start_event.payload["witness"]["location"] == "village_entrance"
    assert start_event.payload["story_context"]["location"] == "村口"

    modified = modified_service.act("player_default", "attack")
    assert modified is not None
    log_entry = modified["log"][0]
    assert log_entry["bonus"] == 10  # 残魂 4 + 旧伤 3 + 厨刀 2 + 公开见证 1
    assert log_entry["damage"] == baseline_damage + 10
    current = modified_service.current("player_default")
    assert current is not None and current["combat"]["modifiers"]["rib_wound"] is True


def test_combat_api_contract(repository: SqliteXiuxianRepository) -> None:
    def _service() -> CombatService:
        return combat

    combat = CombatService(repository)
    app.dependency_overrides[get_combat_service] = _service
    client = TestClient(app)

    assert client.get("/api/combat/player_default").json()["combat"] is None

    started = client.post(
        "/api/combat/start",
        json={"player_id": "player_default", "npc_id": "npc_suwan"},
    )
    assert started.status_code == 200
    body = started.json()
    assert body["status"] == "active" and body["seed"] > 0

    acted = client.post(
        "/api/combat/action", json={"player_id": "player_default", "action": "attack"}
    )
    assert acted.status_code == 200
    assert acted.json()["round"] == 2
    assert acted.json()["log"]

    assert (
        client.post(
            "/api/combat/start",
            json={"player_id": "player_default", "npc_id": "npc_suwan"},
        ).status_code
        == 400
    )
    assert client.get("/api/combat/ghost").status_code == 404
