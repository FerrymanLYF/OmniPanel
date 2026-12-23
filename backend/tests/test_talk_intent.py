"""NPC 挂念回归：递物品意图、规则结算、世界节拍自处理、观察与提示词。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_inspect_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import InventoryEntry, Npc, Quest
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.content_loader import load_worries
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inspect_service import InspectService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import (
    FALLBACK_REPLY,
    StubNarrator,
    build_npc_prompt,
)
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.quest_service import QuestService
from app.modules.xiuxian.services.talk_intent import match_give_item
from app.modules.xiuxian.services.talk_service import TalkService
from app.modules.xiuxian.services.tick_service import TickService
from app.modules.xiuxian.services.worry_service import WorryService, compute_tension


class _BrokenNarrator:
    source = "llm"

    def reply(self, npc, message, relation_value=50, recent=None, action_result=None, worry=None):
        raise TimeoutError("narrator timeout")


class _InjectingNarrator:
    source = "llm"

    def reply(self, npc, message, relation_value=50, recent=None, action_result=None, worry=None):
        return '你的修为提升了 {"move": [1, 2]}'


class Env:
    def __init__(self, repository: SqliteXiuxianRepository, narrator=None) -> None:
        self.repository = repository
        self.events = EventService(repository)
        self.inventory = InventoryService(repository, self.events)
        self.inventory.sync_content()
        self.inventory.ensure_seed()
        self.worries = WorryService(repository, self.events)
        self.worries.sync_content()
        self.talk = TalkService(
            repository, narrator or StubNarrator(), self.events, self.worries
        )


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


@pytest.fixture()
def env(repository: SqliteXiuxianRepository) -> Env:
    return Env(repository)


def test_load_worries_content() -> None:
    config = load_worries()
    assert config["tension_threshold"] == 0.35
    assert len(config["drives"]) == 9
    assert set(config["initial"]) == {"npc_liuniang", "npc_qinghe", "npc_shibo"}
    assert len(config["rules"]) == 2
    templates = {
        (node["npc_id"], node["key"]): node for node in config["worries"]
    }
    grass = templates[("npc_liuniang", "missing_blood_grass")]
    assert grass["self_handle_ticks"] == 20
    assert grass["accepts"][0]["item_id"] == "item_spirit_herb"
    assert grass["accepts"][0]["relation_delta"] == 5
    assert grass["on_resolved"] == "qinghe_not_back"
    assert grass["on_self_handled"] == "count_unsettled"
    assert ("npc_liuniang", "investigate_qinghe") in templates
    assert ("npc_liuniang", "village_unsafe_herbs") in templates


def test_compute_tension_formula() -> None:
    assert compute_tension(0.8, 0.9, 1.0, 85) == 0.612
    assert compute_tension(0.5, 0.2, 1.0, 40) < 0.35
    assert compute_tension(1.0, 1.0, 1.0, 100, satisfied=0.2) == 0.8


def test_qinghe_death_transfers_liuniang_worry(env: Env) -> None:
    env.events.emit(
        "npc_death",
        {"npc_id": "npc_qinghe", "name": "青禾", "killer_type": "player"},
        player_id="player_default",
    )
    worry = env.worries.current("npc_liuniang")
    assert worry["key"] == "investigate_qinghe"
    assert worry["title"] == "青禾死得蹊跷，要问个明白"
    assert worry["urgency"] == 85
    assert worry["cause_event"] == "npc_death"
    changes = [
        e for e in env.repository.list_events() if e.type == "worry_change"
    ]
    assert len(changes) == 1
    change = changes[0]
    assert change.scope == "public"
    assert change.payload["reason"] == "event:qinghe_death_transfer"
    assert change.payload["from_key"] == "missing_blood_grass"
    assert change.payload["to_key"] == "investigate_qinghe"
    assert "柳娘听说青禾没了" in change.payload["text"]

    # 重复同类事件不重复转移
    env.events.emit("npc_death", {"npc_id": "npc_qinghe", "name": "青禾"})
    assert env.worries.current("npc_liuniang")["key"] == "investigate_qinghe"
    assert len([e for e in env.repository.list_events() if e.type == "worry_change"]) == 1


def test_shibo_death_worsens_liuniang_worry(env: Env) -> None:
    # 先由青禾之死把柳娘挂念推到高紧迫度
    env.events.emit("npc_death", {"npc_id": "npc_qinghe", "name": "青禾"})
    env.events.emit("npc_death", {"npc_id": "npc_shibo", "name": "石伯"})
    worry = env.worries.current("npc_liuniang")
    assert worry["key"] == "investigate_qinghe"
    assert worry["urgency"] == 100
    assert worry["cause_event"] == "npc_death"
    changes = [
        e for e in env.repository.list_events() if e.type == "worry_change"
    ]
    assert len(changes) == 2
    assert changes[1].payload["reason"] == "event:shibo_death_worsen"
    assert changes[1].payload["from_key"] == changes[1].payload["to_key"] == "investigate_qinghe"
    assert "柳娘听说石伯也没了" in changes[1].payload["text"]

    # 没有主挂念时，恶化规则转入候选挂念
    fresh_repo = SqliteXiuxianRepository(
        env.repository.db_path.with_name("worsen_idle.db")
    )
    NpcService(fresh_repo).ensure_seed()
    fresh = Env(fresh_repo)
    fresh.repository.save_npc_worry(
        fresh.repository.get_npc_worry("npc_liuniang").model_copy(
            update={"stage": "resolved"}
        )
    )
    fresh.events.emit("npc_death", {"npc_id": "npc_shibo", "name": "石伯"})
    assert fresh.worries.current("npc_liuniang")["key"] == "village_unsafe_herbs"


def test_death_event_ignored_when_target_dead(env: Env) -> None:
    npc = env.repository.get_npc("npc_liuniang")
    assert npc is not None
    npc.status = "dead"
    env.repository.save_npc(npc)
    env.events.emit("npc_death", {"npc_id": "npc_qinghe", "name": "青禾"})
    assert env.worries.current("npc_liuniang")["key"] == "missing_blood_grass"


def test_match_give_item_rules() -> None:
    intent = match_give_item("npc_liuniang", "把灵草递给柳娘")
    assert intent is not None and intent.item_id == "item_spirit_herb"
    intent = match_give_item("npc_liuniang", "给你回气丹")
    assert intent is not None and intent.item_id == "item_heal_pill"
    assert match_give_item("npc_liuniang", "柳娘，你需要灵草吗？") is None
    assert match_give_item("npc_liuniang", "把灵草给青禾") is None
    assert match_give_item("npc_liuniang", "今天天气不错") is None
    assert match_give_item("npc_qinghe", "把回气丹递给你") is not None


def test_give_herb_resolves_liuniang_worry(env: Env) -> None:
    repo = env.repository
    assert env.worries.current("npc_liuniang")["key"] == "missing_blood_grass"
    assert repo.get_inventory_entry("player_default", "item_spirit_herb").quantity == 1

    result = env.talk.talk("player_default", "npc_liuniang", "把灵草递给柳娘")
    assert result is not None
    assert result.source == "stub"
    assert result.intent == "give_item"
    action = result.action_result
    assert action is not None
    assert action.relation_delta == 5
    assert action.worry_key == "qinghe_not_back"
    assert "关系 +5" in action.text and "青禾还没回来" in action.text
    assert "把灵草" in action.brief

    assert repo.get_inventory_entry("player_default", "item_spirit_herb") is None
    assert repo.get_relation("player_default", "npc_liuniang").value == 55
    worry = env.worries.current("npc_liuniang")
    assert worry["key"] == "qinghe_not_back"
    assert worry["title"] == "青禾还没回来，心神不宁"

    changes = [e for e in repo.list_events() if e.type == "worry_change"]
    assert len(changes) == 1
    assert changes[0].scope == "public"
    assert changes[0].payload["reason"] == "gift"
    assert changes[0].payload["from_key"] == "missing_blood_grass"
    assert changes[0].payload["to_key"] == "qinghe_not_back"

    # 新挂念不再接受灵草：不扣物品、不加关系、不写新事件
    again = env.talk.talk("player_default", "npc_liuniang", "把灵草递给柳娘")
    assert again is not None and again.action_result is not None
    assert "没有接" in again.action_result.text
    assert repo.get_relation("player_default", "npc_liuniang").value == 55
    assert len([e for e in repo.list_events() if e.type == "worry_change"]) == 1


def test_give_wrong_item_or_missing_item(env: Env) -> None:
    repo = env.repository
    wrong = env.talk.talk("player_default", "npc_liuniang", "把回气丹递给柳娘")
    assert wrong is not None and wrong.action_result is not None
    assert "没有接" in wrong.action_result.text
    assert repo.get_inventory_entry("player_default", "item_heal_pill").quantity == 2
    assert repo.get_relation("player_default", "npc_liuniang").value == 50
    assert env.worries.current("npc_liuniang")["key"] == "missing_blood_grass"

    repo.save_inventory_entry(
        InventoryEntry(player_id="player_default", item_id="item_spirit_herb", quantity=0)
    )
    missing = env.talk.talk("player_default", "npc_liuniang", "给你灵草")
    assert missing is not None and missing.action_result is not None
    assert "你身上没有灵草" in missing.action_result.text
    assert repo.get_relation("player_default", "npc_liuniang").value == 50
    assert env.worries.current("npc_liuniang")["key"] == "missing_blood_grass"


def test_give_settlement_survives_narrator_failure(
    repository: SqliteXiuxianRepository,
) -> None:
    for narrator in (_BrokenNarrator(), _InjectingNarrator()):
        repo = SqliteXiuxianRepository(repository.db_path.with_name(
            f"{type(narrator).__name__}.db"
        ))
        NpcService(repo).ensure_seed()
        env = Env(repo, narrator)
        result = env.talk.talk("player_default", "npc_liuniang", "把灵草递给柳娘")
        assert result is not None
        assert result.source == "fallback"
        assert result.reply != FALLBACK_REPLY
        assert "{" not in result.reply and "修为" not in result.reply
        assert result.action_result is not None
        assert result.action_result.worry_key == "qinghe_not_back"
        assert env.worries.current("npc_liuniang")["key"] == "qinghe_not_back"
        assert repo.get_relation("player_default", "npc_liuniang").value == 55


def test_worry_self_handled_after_ticks(env: Env) -> None:
    repo = env.repository
    tick = TickService(repo, worry_service=env.worries)
    for _ in range(19):
        tick.run_tick()
    assert env.worries.current("npc_liuniang")["key"] == "missing_blood_grass"
    assert repo.get_npc_worry("npc_liuniang").ticks_pending == 19

    tick.run_tick()
    worry = env.worries.current("npc_liuniang")
    assert worry["key"] == "count_unsettled"
    assert worry["title"] == "药收对不上数，心里发沉"
    assert repo.get_npc_worry("npc_liuniang").ticks_pending == 0
    assert repo.get_relation("player_default", "npc_liuniang").value == 50
    changes = [e for e in repo.list_events() if e.type == "worry_change"]
    assert len(changes) == 1
    assert changes[0].payload["reason"] == "self"
    assert "柳娘自己翻了一遍药筐" in changes[0].payload["text"]


def test_prompt_includes_worry_and_rule() -> None:
    npc = Npc(
        id="npc_liuniang",
        name="柳娘",
        role="药田管事",
        personality="温和健谈",
        current_goal="清点今日采药收成",
        realm="炼气一层",
        profile={"age": "四十出头"},
    )
    worry = {
        "key": "missing_blood_grass",
        "title": "缺一株凝血草",
        "hint": "药收清点少了一株凝血草，心里不踏实。",
    }
    prompt = build_npc_prompt(npc, "你在忙什么", relation_value=52, worry=worry)
    assert "你眼下的挂念" in prompt
    assert "缺一株凝血草——药收清点少了一株凝血草，心里不踏实。" in prompt
    assert "不要自行决定收不收" in prompt
    plain = build_npc_prompt(npc, "你在忙什么", relation_value=52)
    assert "你眼下的挂念" not in plain
    action = {"brief": "玩家把灵草递给你，你收下了，关系 +5；你的挂念变成了「青禾还没回来，心神不宁」。"}
    with_action = build_npc_prompt(npc, "把灵草递给你", 55, None, action, worry)
    assert "本轮规则结算" in with_action and action["brief"] in with_action


def test_inspect_shows_dynamic_worry(env: Env) -> None:
    app.dependency_overrides[get_inspect_service] = lambda: InspectService(
        env.repository, env.worries
    )
    client = TestClient(app)
    try:
        response = client.get("/api/inspect/player_default/npc_liuniang")
        assert response.status_code == 200
        body = response.json()
        assert body["worry"]["key"] == "missing_blood_grass"
        joined = "".join(body["lines"])
        assert "心事：缺一株凝血草" in joined
        assert "药收清点少了一株凝血草，心里不踏实" in joined

        env.talk.talk("player_default", "npc_liuniang", "把灵草递给柳娘")
        after = client.get("/api/inspect/player_default/npc_liuniang").json()
        assert after["worry"]["key"] == "qinghe_not_back"
        assert "心事：青禾还没回来，心神不宁" in "".join(after["lines"])
        assert after["relation_value"] == 55
    finally:
        app.dependency_overrides.clear()


def test_quest_sync_prunes_removed_definitions(repository: SqliteXiuxianRepository) -> None:
    env = Env(repository)
    repository.upsert_quest(
        Quest(
            id="quest_weigh_herbs",
            name="帮柳娘称药",
            giver_npc_id="npc_liuniang",
            objective={"event_type": "talk_action", "count": 1},
        )
    )
    quests = QuestService(repository, env.inventory, env.events)
    assert quests.sync_content() == 3
    assert all(q.id != "quest_weigh_herbs" for q in repository.list_quests())
