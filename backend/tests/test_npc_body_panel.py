"""NPC 身上物品面板回归：五槽位投影、隐藏物门控、赠予/毒草落地与试探动作。"""

from __future__ import annotations

import random
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_inspect_service, get_story_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import InventoryEntry, Player
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatService
from app.modules.xiuxian.services.content_loader import load_npcs
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inspect_service import InspectService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.possession_service import PossessionService
from app.modules.xiuxian.services.story_service import StoryService
from app.modules.xiuxian.services.trade_service import TradeService
from app.modules.xiuxian.services.world_reset_service import WorldResetService


def make_env(tmp_path: Path):
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    npc_service = NpcService(repo)
    npc_service.ensure_seed()
    npc_service.sync_stats()
    events = EventService(repo)
    inventory = InventoryService(repo, events)
    inventory.sync_content()
    inventory.ensure_seed()
    combat = CombatService(repo, events)
    possession = PossessionService(repo, events)
    narrator = StubNarrator()
    story = StoryService(repo, events, narrator, inventory, combat, possession)
    story.sync_content()
    inspect = InspectService(repo, story)
    trade = TradeService(repo, inventory, events)
    return SimpleNamespace(
        repo=repo,
        events=events,
        inventory=inventory,
        story=story,
        inspect=inspect,
        trade=trade,
    )


@pytest.fixture()
def env(tmp_path: Path):
    return make_env(tmp_path)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _slot(detail, key: str):
    return next(slot for slot in detail.body if slot.key == key)


def test_inspect_default_body_fixed_slots_and_no_leak(env) -> None:
    detail = env.inspect.inspect("player_default", "npc_suwan")
    assert detail is not None
    assert [slot.key for slot in detail.body] == [
        "upper", "lower", "shoes", "hand", "carry",
    ]
    assert [slot.label for slot in detail.body] == [
        "上身", "下身", "鞋子", "手里", "随身",
    ]
    upper_names = [item.name for item in _slot(detail, "upper").items]
    assert upper_names == ["素色布裙"]
    assert _slot(detail, "carry").items == []
    dumped = detail.model_dump_json()
    assert "短刃" not in dumped
    assert "剪药短刃" not in dumped


def test_probe_suwan_sleeve_unlocks_blade_in_body(env) -> None:
    result = env.story.apply_action("player_default", "probe_suwan_sleeve")
    assert result.ok is True
    detail = env.inspect.inspect("player_default", "npc_suwan")
    carry = _slot(detail, "carry")
    assert [item.name for item in carry.items] == ["剪药短刃"]
    assert carry.items[0].concealed is True
    assert carry.items[0].source == "content"


def test_gift_item_visible_to_giver_only(env) -> None:
    env.repo.save_player(Player(id="player_b", name="乙修士"))
    env.repo.save_inventory_entry(
        InventoryEntry(player_id="player_default", item_id="item_heal_pill", quantity=2)
    )
    result = env.trade.trade("player_default", "npc_suwan", "item_heal_pill", 1, "gift")
    assert result["ok"] is True

    detail = env.inspect.inspect("player_default", "npc_suwan")
    gifts = [item for item in _slot(detail, "carry").items if item.source == "gift"]
    assert len(gifts) == 1
    assert gifts[0].name == "回气丹"
    assert gifts[0].concealed is True
    assert gifts[0].quantity == 1

    other = env.inspect.inspect("player_b", "npc_suwan")
    assert other is not None
    assert "回气丹" not in other.model_dump_json()


def test_probe_dynamic_item_known_per_player(env) -> None:
    env.repo.save_player(Player(id="player_b", name="乙修士"))
    env.repo.save_player(Player(id="player_c", name="丙修士"))
    env.repo.add_npc_item(
        "npc_zhaoda",
        "item_heal_pill",
        quantity=2,
        slot="carry",
        concealed=True,
        giver_player_id="player_default",
    )

    result = env.story.apply_action(
        "player_b", "probe_npc_items", {"target_npc_id": "npc_zhaoda"}
    )
    assert result.ok is True
    assert "回气丹" in result.rule_text and "×2" in result.rule_text

    b_carry = _slot(env.inspect.inspect("player_b", "npc_zhaoda"), "carry")
    found = [item for item in b_carry.items if item.name == "回气丹"]
    assert len(found) == 1
    assert found[0].concealed is True
    assert found[0].source == "gift"
    assert found[0].quantity == 2

    c_carry = _slot(env.inspect.inspect("player_c", "npc_zhaoda"), "carry")
    assert all(item.name != "回气丹" for item in c_carry.items)


def test_prepare_poison_moves_herb_to_suwan_and_strike_consumes_it(env) -> None:
    assert env.story.apply_action(
        "player_default", "move", {"location": "village_entrance"}
    ).ok
    assert env.story.apply_action("player_default", "gather_poison_herb").ok
    assert env.story.apply_action("player_default", "move", {"location": "home"}).ok

    result = env.story.apply_action("player_default", "prepare_poison")
    assert result.ok is True
    rows = env.repo.list_npc_items("npc_suwan")
    assert [
        (row["item_id"], row["quantity"], row["slot"], row["concealed"])
        for row in rows
    ] == [("item_poison_herb", 1, "carry", True)]
    entry = env.repo.get_inventory_entry("player_default", "item_poison_herb")
    assert entry is None or entry.quantity == 0

    detail = env.inspect.inspect("player_default", "npc_suwan")
    herbs = [item for item in _slot(detail, "carry").items if item.name == "毒草"]
    assert len(herbs) == 1
    assert herbs[0].concealed is True
    assert herbs[0].source == "gift"

    tick = int(env.repo.get_state("tick_seq") or 0)
    salt = f"player_default:suwan_strike:{tick}"
    seed = next(
        value
        for value in range(1, 5000)
        if random.Random(f"{value}:{salt}").randint(1, 100) <= 40
    )
    strike = env.story.apply_action("player_default", "suwan_strike", seed=seed)
    assert strike.ok is True
    assert "倒下" in strike.rule_text
    assert env.repo.list_npc_items("npc_suwan") == []


def test_probe_zhaotu_discovers_money_pouch(env) -> None:
    detail = env.inspect.inspect("player_default", "npc_zhaotu")
    assert _slot(detail, "carry").items == []
    assert "钱袋" not in detail.model_dump_json()
    assert [item.name for item in _slot(detail, "hand").items] == ["杀猪刀"]

    result = env.story.apply_action(
        "player_default", "probe_npc_items", {"target_npc_id": "npc_zhaotu"}
    )
    assert result.ok is True
    assert "钱袋" in result.rule_text
    story = env.repo.get_story_player("player_default") or {}
    assert "zhaotu_money_pouch" in (story.get("known_facts") or [])

    after = env.inspect.inspect("player_default", "npc_zhaotu")
    carry = _slot(after, "carry")
    assert [item.name for item in carry.items] == ["鼓囊囊的钱袋"]
    assert carry.items[0].concealed is True
    assert carry.items[0].source == "content"


def test_probe_without_hidden_items_reports_nothing_more(env) -> None:
    assert env.story.apply_action(
        "player_default", "move", {"location": "village_entrance"}
    ).ok
    result = env.story.apply_action(
        "player_default", "probe_npc_items", {"target_npc_id": "npc_shibo"}
    )
    assert result.ok is True
    assert result.state_changed is False
    assert "再没有别的" in result.rule_text


def test_content_validation_and_world_reset_clear_npc_items(env) -> None:
    assert len(load_npcs()) == 5
    assert env.repo.add_npc_item("npc_suwan", "item_poison_herb", quantity=1) > 0
    env.repo.set_npc_item_known("player_default", "npc_suwan", "item:1", "probe")
    assert env.repo.list_npc_items("npc_suwan")
    assert env.repo.get_npc_item_knowledge("player_default", "npc_suwan") == {"item:1"}

    WorldResetService(env.repo, env.events).reset()
    for npc_id in ("npc_suwan", "npc_zhaotu", "npc_shibo", "npc_zhaoda", "npc_zhaoer"):
        assert env.repo.list_npc_items(npc_id) == []
    assert env.repo.get_npc_item_knowledge("player_default", "npc_suwan") == set()


def test_body_panel_api_contract(env) -> None:
    app.dependency_overrides[get_inspect_service] = lambda: env.inspect
    app.dependency_overrides[get_story_service] = lambda: env.story
    client = TestClient(app)
    response = client.get("/api/inspect/player_default/npc_suwan")
    assert response.status_code == 200
    body = response.json()
    assert [slot["key"] for slot in body["body"]] == [
        "upper", "lower", "shoes", "hand", "carry",
    ]
    assert "短刃" not in response.text

    action = client.post(
        "/api/story/action",
        json={
            "player_id": "player_default",
            "action": "probe_npc_items",
            "params": {"target_npc_id": "npc_suwan"},
        },
    )
    assert action.status_code == 200
    assert action.json()["ok"] is True
