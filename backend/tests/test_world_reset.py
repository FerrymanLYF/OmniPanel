"""世界重置回归：在线清空存档并重建 V3 初始世界，旧进度/事件/多玩家全部清除。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_world_reset_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import Player
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.story_service import StoryService
from app.modules.xiuxian.services.world_reset_service import WorldResetService


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _seeded_env(tmp_path: Path):
    repository = SqliteXiuxianRepository(tmp_path / "world.db")
    npc_service = NpcService(repository)
    npc_service.ensure_seed()
    npc_service.sync_stats()
    events = EventService(repository)
    inventory = InventoryService(repository, events)
    inventory.sync_content()
    inventory.ensure_seed()
    story = StoryService(repository, events, StubNarrator(), inventory)
    story.sync_content()
    return repository, events, inventory, story


def test_reset_clears_all_progress_and_rebuilds_v3_start(tmp_path: Path) -> None:
    repository, events, inventory, story = _seeded_env(tmp_path)
    assert story.apply_action("player_default", "pay_money", {"amount": 10}).ok
    assert story.apply_action("player_default", "protect_suwan").ok
    repository.save_player(Player(id="player_second", name="第二人"))
    events.emit(
        "talk",
        {
            "player_id": "player_default",
            "npc_id": "npc_suwan",
            "relation_delta": 2,
            "intent": "",
        },
        player_id="player_default",
    )
    assert len(repository.list_players()) == 2
    assert repository.list_events()

    result = WorldResetService(repository, events).reset()
    assert result["ok"] is True
    assert result["player_id"] == "player_default"
    assert result["player_name"] == "陈平"
    assert result["npc_count"] == 5
    assert result["tick_seq"] == 0

    players = repository.list_players()
    assert [player.id for player in players] == ["player_default"]
    player = repository.get_player("player_default")
    assert player is not None
    assert (player.name, player.hp, player.max_hp, player.spirit_stones) == (
        "陈平",
        60,
        100,
        20,
    )
    assert any(item.get("name") == "重伤初醒" for item in player.conditions)
    assert repository.list_inventory("player_default") == []

    npcs = repository.list_npcs()
    assert {npc.id for npc in npcs} == {
        "npc_suwan",
        "npc_zhaotu",
        "npc_shibo",
        "npc_zhaoda",
        "npc_zhaoer",
    }
    assert all(npc.status == "alive" for npc in npcs)
    zhaotu = repository.get_story_npc("npc_zhaotu")
    suwan = repository.get_story_npc("npc_suwan")
    assert zhaotu is not None and zhaotu["stage"] == "debt_collection"
    assert zhaotu["patience"] == 3
    assert suwan is not None and suwan.get("plan") == "none"
    assert repository.get_story_player("player_default") is None

    assert repository.list_events() == []
    assert repository.list_dialogues("player_default", "npc_suwan") == []
    assert repository.get_relation("player_default", "npc_suwan").value == 50
    assert repository.get_state("tick_seq") is None
    assert repository.get_item("item_heal_pill") is not None

    view = story.view("player_default")
    assert view is not None
    assert view.opening["seen"] is False
    assert [beat["id"] for beat in view.opening["beats"]] == [
        "op_ego", "op_1", "op_2", "op_3", "op_4", "op_5", "op_6", "op_shell",
    ]
    assert view.location.id == "home"
    assert view.known_facts == []
    assert view.ending is None


def test_world_reset_api_requires_confirm(tmp_path: Path) -> None:
    repository, events, _, _ = _seeded_env(tmp_path)
    repository.save_player(Player(id="player_extra", name="旧角色"))
    service = WorldResetService(repository, events)
    app.dependency_overrides[get_world_reset_service] = lambda: service
    client = TestClient(app)

    rejected = client.post("/api/world/reset", json={})
    assert rejected.status_code == 400
    assert "确认" in rejected.json()["detail"]
    assert repository.get_player("player_extra") is not None

    response = client.post("/api/world/reset", json={"confirm": True})
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "ok": True,
        "message": "世界已重置，回到陈平开局。",
        "player_id": "player_default",
        "player_name": "陈平",
        "npc_count": 5,
        "tick_seq": 0,
    }
    assert [player.id for player in repository.list_players()] == ["player_default"]
