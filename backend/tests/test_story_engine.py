"""V3 新手村剧情引擎测试：规则唯一权威、五条路线、离线推演与 LLM 边界。"""

from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_story_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatService
from app.modules.xiuxian.services.content_loader import load_story
from app.modules.xiuxian.services.death_service import DeathService
from app.modules.xiuxian.services.event_registry import EVENT_REGISTRY
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inspect_service import InspectService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.possession_service import PossessionService
from app.modules.xiuxian.services.story_service import StoryService
from app.modules.xiuxian.services.talk_service import TalkService
from app.modules.xiuxian.services.tick_service import TickService


class RecordingNarrator:
    source = "llm"

    def __init__(self, reply_text: str = "我听着呢。", mode: str = "ok") -> None:
        self.reply_text = reply_text
        self.mode = mode
        self.calls: list[dict] = []

    def reply(
        self,
        npc,
        message,
        relation_value=50,
        recent=None,
        action_result=None,
        worry=None,
        story_context=None,
    ):
        self.calls.append(
            {
                "npc": npc.id,
                "message": message,
                "worry": worry,
                "story_context": story_context,
                "action_result": action_result,
            }
        )
        if self.mode == "raise":
            raise TimeoutError("narrator timeout")
        if self.mode == "inject":
            return '{"relation_delta": 99}'
        return self.reply_text


@dataclass
class Env:
    repository: SqliteXiuxianRepository
    events: EventService
    inventory: InventoryService
    combat: CombatService
    possession: PossessionService
    story: StoryService
    talk: TalkService
    inspect: InspectService
    tick: TickService
    narrator: object

    def npc_state(self, npc_id: str) -> dict:
        return self.repository.get_story_npc(npc_id) or {}

    def player_story(self, player_id: str = "player_default") -> dict:
        return self.repository.get_story_player(player_id) or {}

    def event_types(self) -> list[str]:
        return [event.type for event in self.repository.list_events()]


def make_env(tmp_path: Path, narrator=None) -> Env:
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
    active_narrator = narrator or StubNarrator()
    story = StoryService(repo, events, active_narrator, inventory, combat, possession)
    story.sync_content()
    talk = TalkService(repo, active_narrator, events, story)
    inspect = InspectService(repo, story)
    tick = TickService(repo, story_service=story)
    return Env(
        repo, events, inventory, combat, possession, story, talk, inspect, tick, active_narrator
    )


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _seed_for(salt: str, predicate) -> int:
    for seed in range(1, 5000):
        roll = random.Random(f"{seed}:{salt}").randint(1, 100)
        if predicate(roll):
            return seed
    raise AssertionError("未找到满足条件的种子")


def _prepare_suwan_feign(env: Env) -> None:
    assert env.story.apply_action("player_default", "protect_suwan").ok
    assert env.story.apply_action(
        "player_default", "show_memory", {"target_npc_id": "npc_suwan"}
    ).ok
    assert env.story.apply_action(
        "player_default", "collude_suwan", {"plan": "feign_obey"}
    ).ok


def _prepare_coop_kill(env: Env) -> None:
    assert env.story.apply_action("player_default", "search_house", {"target": "room"}).ok
    for action in ("protect_suwan", "scold_zhaotu", "protect_suwan", "scold_zhaotu"):
        assert env.story.apply_action("player_default", action).ok
    assert env.story.apply_action("player_default", "use_soul_coop").ok


# 1. 内容与初始状态 / 开场 ack / API
def test_content_initial_view_and_ack_opening(tmp_path: Path) -> None:
    config = load_story()
    assert config["scenario_version"] == "v3"
    env = make_env(tmp_path)

    view = env.story.view("player_default")
    assert view is not None
    assert view.opening["seen"] is False
    assert [beat["id"] for beat in view.opening["beats"]] == [
        "op_ego", "op_1", "op_2", "op_3", "op_4", "op_5", "op_6", "op_shell"
    ]
    ego_beat = view.opening["beats"][0]
    assert ego_beat["kind"] == "ego"
    assert "无名客" in ego_beat["text"] and "现代人" in ego_beat["text"]
    assert "{" not in ego_beat["text"] and "}" not in ego_beat["text"]
    shell_beat = view.opening["beats"][-1]
    assert shell_beat["kind"] == "memory"
    assert "无名客" in shell_beat["text"]
    memory_text = "".join(
        beat["text"] for beat in view.opening["beats"] if beat["kind"] == "memory"
    )
    assert "三十灵石" in memory_text and "苏晚" in memory_text
    assert "暗格" not in memory_text and "短刃" not in memory_text
    assert view.dilemma.scene_scope == "门外"
    assert view.location.id == "home"
    assert {actor.name for actor in view.actors} == {"苏晚", "赵屠", "赵大", "赵二"}
    assert view.known_facts == []
    assert view.available_actions
    assert view.dilemma.stage == "debt_collection"
    assert view.ending is None

    ack = env.story.apply_action("player_default", "ack_opening")
    assert ack.ok is True
    assert env.story.view("player_default").opening["seen"] is True
    # 幂等：重复 ack 不报错、不清空状态
    assert env.story.apply_action("player_default", "ack_opening").ok is True
    assert env.story.view("player_default").opening["seen"] is True

    service = env.story
    app.dependency_overrides[get_story_service] = lambda: service
    client = TestClient(app)
    response = client.get("/api/story/player_default")
    assert response.status_code == 200
    body = response.json()
    assert body["location"]["id"] == "home"
    assert body["opening"]["seen"] is True
    assert client.get("/api/story/ghost").status_code == 404

    action = client.post(
        "/api/story/action",
        json={"player_id": "player_default", "action": "search_house", "params": {"target": "stove"}},
    )
    assert action.status_code == 200
    assert action.json()["ok"] is True
    assert "地契" in action.json()["rule_text"]

    assert client.post("/api/story/opening/ack", json={"player_id": "player_default"}).status_code == 204
    assert client.post("/api/story/action", json={"player_id": "ghost", "action": "refuse"}).status_code == 404


# 2. 赵屠三阶升级
def test_zhaotu_three_stage_escalation(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    lines: list[str] = []

    pay = env.story.apply_action("player_default", "pay_money", {"amount": 10})
    assert pay.ok is True
    z = env.npc_state("npc_zhaotu")
    assert z["stage"] == "humiliate_and_test"
    assert z["debt_remaining"] == 20
    assert z["patience"] == 3
    lines.append(pay.rule_text)

    accept1 = env.story.apply_action("player_default", "accept_terms")
    assert accept1.ok is True
    z = env.npc_state("npc_zhaotu")
    assert z["stage"] == "degrade_and_take"
    assert z["patience"] == 3
    lines.append(accept1.rule_text)

    accept2 = env.story.apply_action("player_default", "feign_obey")
    assert accept2.ok is True
    z = env.npc_state("npc_zhaotu")
    assert z["stage"] == "violent_force"
    lines.append(accept2.rule_text)

    config = load_story()
    stage_lines = [
        config["zhaotu"]["stage_lines"][stage]
        for stage in ("debt_collection", "humiliate_and_test", "degrade_and_take", "violent_force")
    ]
    assert len(set(stage_lines)) == 4
    assert len(set(lines)) == 3

    escalates = [
        event for event in env.repository.list_events() if event.type == "zhaotu_escalate"
    ]
    assert [event.payload["stage"] for event in escalates] == [
        "humiliate_and_test",
        "degrade_and_take",
        "violent_force",
    ]
    assert all(event.scope == "public" and event.owner_player_id is None for event in escalates)


# 3. 残魂协作与反扑
def test_soul_sync_unlocks_facts_and_coop(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    assert env.story.view("player_default") is not None
    assert env.player_story()["soul_sync"] == 35

    protect = env.story.apply_action("player_default", "protect_suwan")
    assert protect.ok is True
    assert env.player_story()["soul_sync"] == 45
    assert "zhaotu_rib_wound" in env.player_story()["known_facts"]
    assert "soul_echo" in env.event_types()

    env.story.apply_action("player_default", "search_house", {"target": "stove"})
    hide = env.story.apply_action("player_default", "hide_deed")
    assert hide.ok is True
    assert env.player_story()["soul_sync"] == 53

    env.story.apply_action("player_default", "scold_zhaotu")
    assert env.player_story()["soul_sync"] == 61
    assert "deed_location" in env.player_story()["known_facts"]
    assert "shibo_debt" in env.player_story()["known_facts"]

    env.story.apply_action("player_default", "show_memory", {"target_npc_id": "npc_suwan"})
    assert env.player_story()["soul_sync"] == 71
    view = env.story.view("player_default")
    assert any(action.key == "use_soul_coop" for action in view.available_actions)

    coop = env.story.apply_action("player_default", "use_soul_coop")
    assert coop.ok is True
    assert env.player_story()["flags"]["soul_coop_active"] is True
    assert env.player_story()["soul_sync"] == 51
    assert env.story.apply_action("player_default", "use_soul_coop").ok is False


def test_soul_backlash_on_betrayal(tmp_path: Path) -> None:
    env = make_env(tmp_path)

    result = env.story.apply_action("player_default", "hand_over_suwan")
    assert result.ok is True
    player = env.repository.get_player("player_default")
    assert player is not None and player.hp == 50
    story = env.player_story()
    assert story["ending"] == "ruin"
    assert story["soul_hostility"] == 30
    assert story["soul_sync"] == 15
    assert story["deviation"] == 20
    z = env.npc_state("npc_zhaotu")
    assert z["suspicion_of_player"] == 20
    s = env.npc_state("npc_suwan")
    assert s["suspicion"] >= 40 and s["trust"] <= 30
    backlash = [
        event for event in env.repository.list_events() if event.type == "soul_backlash"
    ]
    assert backlash and "残魂" in backlash[0].payload["text"]
    assert backlash[0].scope == "private" and backlash[0].owner_player_id == "player_default"

    env2 = make_env(tmp_path / "second")
    sign = env2.story.apply_action("player_default", "sign_indenture")
    assert sign.ok is True
    assert env2.player_story()["ending"] == "ruin"
    assert "soul_backlash" in env2.event_types()


# 4. 苏晚变量、计划与刺杀
def test_suwan_trust_plans_and_strike_paths(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    env.story.apply_action("player_default", "protect_suwan")
    env.story.apply_action("player_default", "show_memory", {"target_npc_id": "npc_suwan"})
    s = env.npc_state("npc_suwan")
    assert s["trust"] >= 70 and s["resolve"] >= 50 and s["suspicion"] <= 20

    collude = env.story.apply_action(
        "player_default", "collude_suwan", {"plan": "feign_obey"}
    )
    assert collude.ok is True
    assert env.npc_state("npc_suwan")["plan"] == "feign_obey"
    view = env.story.view("player_default")
    assert any(action.key == "suwan_strike" for action in view.available_actions)

    salt = "player_default:suwan_strike:0"
    success_seed = _seed_for(salt, lambda roll: roll <= 35)
    fail_seed = _seed_for(salt, lambda roll: roll > 35)

    fail_env = make_env(tmp_path / "fail")
    _prepare_suwan_feign(fail_env)
    failed = fail_env.story.apply_action("player_default", "suwan_strike", seed=fail_seed)
    assert failed.ok is True
    assert fail_env.repository.get_npc("npc_zhaotu").status == "alive"
    assert fail_env.npc_state("npc_zhaotu")["stage"] == "violent_force"
    assert fail_env.npc_state("npc_suwan")["plan"] == "hide_scissors"
    strike_events = [
        event for event in fail_env.repository.list_events() if event.type == "suwan_strike"
    ]
    assert strike_events[-1].payload["success"] is False

    env_ok = make_env(tmp_path / "ok")
    _prepare_suwan_feign(env_ok)
    succeeded = env_ok.story.apply_action("player_default", "suwan_strike", seed=success_seed)
    assert succeeded.ok is True
    npc = env_ok.repository.get_npc("npc_zhaotu")
    assert npc is not None and npc.status == "dead"
    assert npc.killer_type == "npc" and npc.killer_id == "npc_suwan"
    assert env_ok.player_story()["ending"] == "zhaotu_defeated"
    assert env_ok.player_story()["flags"]["zhaotu_dead_by_other"] is True


def test_suwan_weakness_and_fear_plans(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    env.story.apply_action("player_default", "accept_terms")
    assert env.npc_state("npc_suwan")["plan"] == "none"

    # 软弱退让叠加上残魂反扑的信任惩罚，苏晚逐步滑向自我牺牲
    env.story.apply_action("player_default", "accept_terms")
    s = env.npc_state("npc_suwan")
    assert s["trust"] <= 20 and s["fear"] >= 80
    assert s["plan"] == "self_sacrifice"

    env.story.apply_action("player_default", "accept_terms")
    s = env.npc_state("npc_suwan")
    assert s["trust"] < 25
    assert s["plan"] == "self_sacrifice"
    assert "suwan_state" in env.event_types()


# 5. 石伯立场、路引、公开作证与击杀后的反应
def test_shibo_stance_and_road_pass(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    env.story.apply_action("player_default", "move", {"location": "village_entrance"})

    neutral = env.story.apply_action("player_default", "ask_shibo")
    assert neutral.ok is True
    assert not env.inventory.list_items("player_default") or all(
        item["item_id"] != "item_road_pass"
        for item in env.inventory.list_items("player_default")
    )

    paid = env.story.apply_action("player_default", "pay_son_debt")
    assert paid.ok is True
    assert env.npc_state("npc_shibo")["stance"] == "persuaded"
    assert any(
        event.type == "face_slap" and event.payload["tier"] == 2
        for event in env.repository.list_events()
    )
    ask = env.story.apply_action("player_default", "ask_shibo")
    assert ask.ok is True
    assert env.repository.get_inventory_entry("player_default", "item_road_pass").quantity == 1
    assert env.player_story()["flags"]["shibo_will_testify"] is True

    env_mem = make_env(tmp_path / "mem")
    env_mem.story.apply_action("player_default", "move", {"location": "village_entrance"})
    env_mem.story.apply_action(
        "player_default", "show_memory", {"target_npc_id": "npc_shibo"}
    )
    assert "shibo_debt" in env_mem.player_story()["known_facts"]
    assert env_mem.npc_state("npc_shibo")["stance"] == "sympathy"

    env_expose = make_env(tmp_path / "expose")
    env_expose.story.apply_action("player_default", "move", {"location": "village_entrance"})
    exposed = env_expose.story.apply_action("player_default", "expose_zhaotu")
    assert exposed.ok is True
    assert env_expose.npc_state("npc_shibo")["stance"] == "persuaded"
    assert env_expose.npc_state("npc_zhaotu")["patience"] == 2
    assert any(
        event.type == "face_slap" and event.payload["tier"] == 2
        for event in env_expose.repository.list_events()
    )


def test_shibo_reaction_after_zhaotu_killed(tmp_path: Path) -> None:
    salt = "player_default:suwan_strike:0"
    seed = _seed_for(salt, lambda roll: roll <= 25)

    env_bound = make_env(tmp_path / "bound")
    env_bound.story.apply_action("player_default", "move", {"location": "village_entrance"})
    env_bound.story.apply_action("player_default", "pay_son_debt")
    env_bound.story.apply_action("player_default", "move", {"location": "home"})
    env_bound.story.apply_action(
        "player_default", "collude_suwan", {"plan": "feign_obey"}
    )
    assert env_bound.story.apply_action("player_default", "suwan_strike", seed=seed).ok
    shibo_events = [
        event for event in env_bound.repository.list_events() if event.type == "shibo_stance"
    ]
    assert any(event.payload.get("event") == "cover_up" for event in shibo_events)
    assert env_bound.npc_state("npc_shibo")["stance"] == "persuaded"

    env_neutral = make_env(tmp_path / "neutral")
    env_neutral.story.apply_action(
        "player_default", "collude_suwan", {"plan": "feign_obey"}
    )
    assert env_neutral.story.apply_action("player_default", "suwan_strike", seed=seed).ok
    assert env_neutral.npc_state("npc_shibo")["patrol_alert"] is True
    shibo_events = [
        event for event in env_neutral.repository.list_events() if event.type == "shibo_stance"
    ]
    assert any(event.payload.get("event") == "alert" for event in shibo_events)


# 6. 打脸与见证者乘数 / tier3 / 结局
def test_face_slap_tiers_and_witness_multiplier(tmp_path: Path) -> None:
    salt = "player_default:ambush:0"
    seed = _seed_for(salt, lambda roll: roll <= 70)

    env_home = make_env(tmp_path / "home")
    env_home.story.apply_action("player_default", "search_house", {"target": "room"})
    env_home.story.apply_action("player_default", "recall_soul_memory")
    ambush_home = env_home.story.apply_action(
        "player_default", "ambush_zhaotu", seed=seed
    )
    assert ambush_home.ok is True
    assert env_home.npc_state("npc_zhaotu")["stage"] == "vendetta"
    slap_home = [
        event for event in env_home.repository.list_events() if event.type == "face_slap"
    ][-1]
    assert slap_home.payload["tier"] == 1
    assert slap_home.payload["witness_multiplier"] == 0.3
    assert slap_home.scope == "public"

    env_public = make_env(tmp_path / "public")
    env_public.story.apply_action("player_default", "move", {"location": "village_entrance"})
    env_public.story.apply_action("player_default", "search_house", {"target": "room"})
    env_public.story.apply_action("player_default", "recall_soul_memory")
    ambush_public = env_public.story.apply_action(
        "player_default", "ambush_zhaotu", seed=seed
    )
    assert ambush_public.ok is True
    slap_public = [
        event for event in env_public.repository.list_events() if event.type == "face_slap"
    ][-1]
    assert slap_public.payload["tier"] == 1
    assert slap_public.payload["witness_multiplier"] == 1.5
    assert slap_public.payload["location"] == "village_entrance"


def test_coop_ambush_tier3_and_ending(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    _prepare_coop_kill(env)
    assert env.player_story()["soul_sync"] >= 51

    seed = _seed_for("player_default:ambush:0", lambda roll: roll <= 95)
    result = env.story.apply_action("player_default", "ambush_zhaotu", seed=seed)
    assert result.ok is True
    npc = env.repository.get_npc("npc_zhaotu")
    assert npc is not None and npc.status == "dead"
    assert npc.killer_type == "player"
    assert env.npc_state("npc_zhaotu")["stage"] == "dead_or_retreat"
    assert env.player_story()["ending"] == "zhaotu_defeated"

    events = env.repository.list_events()
    assert any(event.type == "face_slap" and event.payload["tier"] == 3 for event in events)
    assert any(event.type == "story_ending" for event in events)
    assert env.story.view("player_default").ending.key == "zhaotu_defeated"


def test_fight_zhaotu_persists_modifiers_witness_and_context(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    env.story.apply_action("player_default", "search_house", {"target": "room"})
    env.story.apply_action("player_default", "recall_soul_memory")
    env.story.apply_action("player_default", "protect_suwan")
    env.story.apply_action("player_default", "protect_suwan")

    result = env.story.apply_action("player_default", "fight_zhaotu", seed=42)
    assert result.ok is True
    current = env.combat.current("player_default")
    assert current is not None and current["combat"] is not None
    combat = current["combat"]
    assert combat["modifiers"]["kitchen_knife"] is True
    assert combat["modifiers"]["rib_wound"] is True
    assert combat["modifiers"]["soul_bonus"] >= 2
    assert combat["witness"]["location"] == "home"
    assert combat["witness"]["multiplier"] == 0.3
    start_event = [
        event for event in env.repository.list_events() if event.type == "combat_start"
    ][-1]
    assert start_event.payload["modifiers"]["kitchen_knife"] is True
    assert start_event.payload["witness"]["multiplier"] == 0.3
    assert start_event.payload["story_context"]["stage"] == "debt_collection"

    acted = env.story.apply_action("player_default", "combat_attack")
    assert acted.ok is True
    assert acted.debug["combat"]["log"][0]["bonus"] == (
        combat["modifiers"]["soul_bonus"] + 3 + 2
    )


# 7. 逃跑路线
def test_flee_alone_and_with_suwan(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    env.story.apply_action("player_default", "move", {"location": "village_entrance"})
    blocked = env.story.apply_action("player_default", "flee_alone")
    assert blocked.ok is False
    assert "路引" in blocked.rule_text

    env.story.apply_action("player_default", "move", {"location": "home"})
    env.story.apply_action("player_default", "search_house", {"target": "trunk"})
    assert env.repository.get_player("player_default").spirit_stones == 60
    env.story.apply_action("player_default", "move", {"location": "village_entrance"})
    assert env.story.apply_action("player_default", "bribe_shibo").ok
    assert env.story.apply_action("player_default", "ask_shibo").ok
    escaped = env.story.apply_action("player_default", "flee_alone")
    assert escaped.ok is True
    assert env.player_story()["ending"] == "escape_alone"
    events = env.repository.list_events()
    assert any(event.type == "suwan_state" for event in events)
    assert env.story.view("player_default").available_actions == []

    env_with = make_env(tmp_path / "with")
    env_with.story.apply_action("player_default", "search_house", {"target": "trunk"})
    env_with.story.apply_action("player_default", "move", {"location": "village_entrance"})
    env_with.story.apply_action("player_default", "pay_son_debt")
    assert env_with.story.apply_action("player_default", "ask_shibo").ok
    env_with.story.apply_action("player_default", "move", {"location": "home"})
    env_with.story.apply_action("player_default", "protect_suwan")
    env_with.story.apply_action(
        "player_default", "show_memory", {"target_npc_id": "npc_suwan"}
    )
    collude = env_with.story.apply_action(
        "player_default", "collude_suwan", {"plan": "flee_with_player"}
    )
    assert collude.ok is True
    env_with.story.apply_action("player_default", "move", {"location": "village_entrance"})
    together = env_with.story.apply_action("player_default", "flee_with_suwan")
    assert together.ok is True
    assert env_with.player_story()["ending"] == "escape_with_suwan"


# 8. 邪道/夺舍窗口
def test_possession_window_and_direct_kill_excluded(tmp_path: Path) -> None:
    salt = "player_default:suwan_strike:0"
    success_seed = _seed_for(salt, lambda roll: roll <= 35)
    detected_seed = next(
        seed for seed in range(1, 50) if random.Random(seed).randint(1, 100) > 48
    )
    unnoticed_seed = next(
        seed for seed in range(1, 50) if random.Random(seed).randint(1, 100) <= 48
    )

    env = make_env(tmp_path / "possess")
    _prepare_suwan_feign(env)
    assert env.story.apply_action("player_default", "suwan_strike", seed=success_seed).ok
    pool = DeathService(env.repository).pool()
    assert "npc_zhaotu" in {entry["npc_id"] for entry in pool["npcs"]}
    actions = env.story.view("player_default").available_actions
    assert any(action.key == "attempt_possess_zhaotu" for action in actions)

    before_suspicion = env.npc_state("npc_suwan")["suspicion"]
    entered = env.story.apply_action(
        "player_default", "attempt_possess_zhaotu", seed=detected_seed
    )
    assert entered.ok is True
    assert env.player_story()["ending"] == "possess_zhaotu"
    assert env.player_story()["flags"]["possessed_host"] == "npc_zhaotu"
    assert env.player_story()["flags"]["thugs_alerted"] is True
    assert env.npc_state("npc_suwan")["suspicion"] == before_suspicion + 20
    possession = env.possession.view("player_default")
    assert possession["state"] == "takeover"
    assert possession["possession"]["npc_id"] == "npc_zhaotu"
    events = env.repository.list_events()
    assert any(event.type == "story_ending" for event in events)
    assert any(
        event.type == "thug_event"
        and event.payload.get("event") == "possessed_detected"
        for event in events
    )

    # 未被旧识察觉时：苏晚怀疑增幅更小、喽啰不警觉，但仍有公开动静
    env_unseen = make_env(tmp_path / "unseen")
    _prepare_suwan_feign(env_unseen)
    assert env_unseen.story.apply_action(
        "player_default", "suwan_strike", seed=success_seed
    ).ok
    before_unseen = env_unseen.npc_state("npc_suwan")["suspicion"]
    unseen = env_unseen.story.apply_action(
        "player_default", "attempt_possess_zhaotu", seed=unnoticed_seed
    )
    assert unseen.ok is True
    assert env_unseen.npc_state("npc_suwan")["suspicion"] == before_unseen + 10
    assert env_unseen.player_story()["flags"]["thugs_alerted"] is False
    assert any(
        event.type == "thug_event"
        and event.payload.get("event") == "possessed_unnoticed"
        for event in env_unseen.repository.list_events()
    )

    env_late = make_env(tmp_path / "late")
    _prepare_suwan_feign(env_late)
    assert env_late.story.apply_action(
        "player_default", "suwan_strike", seed=success_seed
    ).ok
    env_late.repository.set_state("tick_seq", str(3 * 120 + 1))
    assert DeathService(env_late.repository).pool()["npcs"] == []
    expired = env_late.story.apply_action(
        "player_default", "attempt_possess_zhaotu", seed=7
    )
    assert expired.ok is False
    assert "期限" in expired.rule_text

    env_direct = make_env(tmp_path / "direct")
    _prepare_coop_kill(env_direct)
    coop_seed = _seed_for("player_default:ambush:0", lambda roll: roll <= 95)
    assert env_direct.story.apply_action(
        "player_default", "ambush_zhaotu", seed=coop_seed
    ).ok
    npc = env_direct.repository.get_npc("npc_zhaotu")
    assert npc is not None and npc.killer_type == "player"
    assert DeathService(env_direct.repository).pool()["npcs"] == []
    denied = env_direct.story.apply_action(
        "player_default", "attempt_possess_zhaotu", seed=7
    )
    assert denied.ok is False


# 9. 离线节拍演化与回归摘要
def test_offline_tick_evolution_and_summary(tmp_path: Path) -> None:
    env = make_env(tmp_path)

    env.tick.run_tick()
    env.tick.run_tick()
    z = env.npc_state("npc_zhaotu")
    assert z["stage"] == "debt_collection"
    assert z["patience"] == 1
    assert any(event.type == "zhaotu_warning" for event in env.repository.list_events())

    env.tick.run_tick()
    assert env.npc_state("npc_zhaotu")["stage"] == "humiliate_and_test"

    for _ in range(12):
        env.tick.run_tick()
    z = env.npc_state("npc_zhaotu")
    assert z["stage"] == "violent_force"
    assert env.npc_state("npc_suwan")["plan"] == "hide_scissors"
    assert env.story._get_world_flag("home_taken") is True
    assert env.story._get_world_flag("suwan_status") == "captured"
    assert env.npc_state("npc_shibo")["stance"] == "fear"

    events = env.repository.list_events()
    capture_events = [
        event
        for event in events
        if event.type == "zhaotu_escalate"
        and event.payload.get("reason") == "offline_capture"
    ]
    assert len(capture_events) == 1
    assert any(event.type == "shibo_stance" for event in events)

    view = env.story.view("player_default")
    assert view.offline_summary
    texts = {str(event.payload.get("text", "")) for event in events}
    assert all(line in texts for line in view.offline_summary)
    assert any("占了土屋" in line for line in view.offline_summary)
    # 读取后游标前进：再次进入不重复播报
    assert env.story.view("player_default").offline_summary == []

    # 同一 tick 不连跳两级
    env2 = make_env(tmp_path / "no_jump")
    env2.tick.run_tick()
    env2.tick.run_tick()
    assert env2.npc_state("npc_zhaotu")["stage"] == "debt_collection"


# 10. 事件注册、可见性、source 四值、LLM 边界
def test_events_and_source_values_and_llm_boundary(tmp_path: Path) -> None:
    for event_type in (
        "story_action",
        "zhaotu_escalate",
        "zhaotu_warning",
        "suwan_state",
        "suwan_strike",
        "shibo_stance",
        "face_slap",
        "thug_event",
        "soul_echo",
        "soul_backlash",
        "story_ending",
    ):
        assert event_type in EVENT_REGISTRY

    recorder = RecordingNarrator("我听着呢。")
    env = make_env(tmp_path / "llm", recorder)
    refused = env.story.apply_action("player_default", "refuse")
    assert refused.ok is True
    assert refused.source == "llm"
    assert refused.reply == "我听着呢。"
    ctx = recorder.calls[-1]["story_context"]
    assert ctx["stage_label"]
    assert "旧伤" not in str(ctx)
    assert ctx["known_facts"] == []

    inspect = env.inspect.inspect("player_default", "npc_zhaotu")
    assert inspect is not None
    assert "旧伤" not in "".join(inspect.lines)
    assert env.player_story()["known_facts"] == []
    recalled = env.story.apply_action("player_default", "recall_soul_memory")
    assert recalled.ok is True
    assert "zhaotu_rib_wound" in env.player_story()["known_facts"]
    env.story.apply_action("player_default", "refuse")
    ctx_after = recorder.calls[-1]["story_context"]
    assert any("旧伤" in label for label in ctx_after["known_facts"])

    env.story.apply_action("player_default", "protect_suwan")
    suwan_events = [
        event for event in env.repository.list_events() if event.type == "suwan_state"
    ]
    assert suwan_events and suwan_events[-1].scope == "public"
    assert suwan_events[-1].owner_player_id is None

    story_actions = [
        event for event in env.repository.list_events() if event.type == "story_action"
    ]
    assert story_actions
    assert all(
        event.scope == "private" and event.owner_player_id == "player_default"
        for event in story_actions
    )

    env_rule = make_env(tmp_path / "rule")
    searched = env_rule.story.apply_action("player_default", "search_house", {"target": "stove"})
    assert searched.source == "rule"
    assert searched.reply == ""
    stub_action = env_rule.story.apply_action("player_default", "protect_suwan")
    assert stub_action.source == "template"
    assert stub_action.reply

    env_broken = make_env(tmp_path / "broken", RecordingNarrator(mode="raise"))
    fallback = env_broken.story.apply_action("player_default", "refuse")
    assert fallback.source == "fallback"
    assert fallback.reply

    env_inject = make_env(tmp_path / "inject", RecordingNarrator(mode="inject"))
    filtered = env_inject.story.apply_action("player_default", "refuse")
    assert filtered.source == "fallback"
    assert "{" not in filtered.reply

    env_talk = make_env(tmp_path / "talk")
    talk_result = env_talk.talk.talk("player_default", "npc_zhaotu", "一文不给")
    assert talk_result is not None
    assert talk_result.intent == "refuse"
    assert talk_result.action_result is not None
    assert talk_result.source == "template"
    assert talk_result.reply
    assert talk_result.state_changed is True
    assert env_talk.npc_state("npc_zhaotu")["patience"] == 2
    assert {talk_result.source} <= {"llm", "template", "rule", "fallback"}


# 11. 输入化后：通用动作、渐进取证与时间压迫
def test_survey_and_input_triggered_hidden_facts(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    suwan_inspect = env.inspect.inspect("player_default", "npc_suwan")
    assert suwan_inspect is not None
    assert suwan_inspect.mood_label == "惊惧、戒备"
    assert suwan_inspect.lines == [suwan_inspect.observation]
    assert "短刃" not in "".join(suwan_inspect.lines)
    assert env.player_story()["known_facts"] == []

    survey = env.story.apply_action("player_default", "search_house", {"target": "survey"})
    assert survey.ok is True
    assert "砖缝" in survey.rule_text
    assert "滚出来" not in survey.rule_text
    assert "滚出来" in survey.scene_text
    assert "获得" not in survey.rule_text
    assert env.inventory.list_items("player_default") == []
    assert env.player_story()["known_facts"] == []
    assert env.player_story()["flags"]["delay_turns"] == 1

    stove = env.story.apply_action("player_default", "search_house", {"target": "stove"})
    assert stove.ok is True
    assert env.repository.get_inventory_entry("player_default", "item_land_deed").quantity == 1
    assert "deed_location" in env.player_story()["known_facts"]
    assert env.player_story()["flags"]["delay_turns"] == 0

    probe = env.story.apply_action("player_default", "probe_suwan_sleeve")
    assert probe.ok is True
    assert "suwan_blade" in env.player_story()["known_facts"]
    assert "短刃" in probe.rule_text
    again = env.story.apply_action("player_default", "probe_suwan_sleeve")
    assert again.ok is True and "又缩了缩" in again.rule_text


def test_delay_pressure_on_unrelated_talk_and_generic_actions(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    first = env.talk.talk("player_default", "npc_suwan", "你多大了？")
    assert first is not None
    assert first.source == "template"
    assert "保住命" in first.reply or "什么时候" in first.reply
    assert "短刃" not in first.reply and "旧伤" not in first.reply and "毒草" not in first.reply
    assert "狠踹一脚门板" in first.scene_text
    assert env.npc_state("npc_zhaotu")["stage"] == "debt_collection"
    assert env.npc_state("npc_zhaotu")["patience"] == 2
    assert env.player_story()["flags"]["delay_turns"] == 1

    second = env.talk.talk("player_default", "npc_suwan", "今天天气怎么样？")
    assert second is not None
    assert "门闩咔啦裂开" in second.scene_text
    assert "塌开" not in second.scene_text
    assert env.npc_state("npc_zhaotu")["stage"] == "debt_collection"
    assert env.npc_state("npc_zhaotu")["patience"] == 1
    assert env.player_story()["flags"]["delay_turns"] == 2
    events = env.repository.list_events()
    warnings = [e for e in events if e.type == "zhaotu_warning" and e.payload.get("reason") == "linger"]
    assert len(warnings) == 2 and warnings[0].payload["text"] != warnings[1].payload["text"]

    # 第 3 次拖延：门板塌开，赵屠带人进屋，正文不再复读门外踹门
    third = env.talk.talk("player_default", "npc_suwan", "今天天气怎么样？")
    assert third is not None
    assert "破木门轰然塌开" in third.scene_text and "踩住你胸口" in third.scene_text
    assert env.npc_state("npc_zhaotu")["stage"] == "degrade_and_take"
    assert env.player_story()["flags"]["door_broken"] is True
    assert env.player_story()["flags"]["delay_turns"] == 0
    assert env.story.view("player_default").dilemma.scene_scope == "屋里"
    assert any(
        event.type == "zhaotu_escalate" and event.payload.get("reason") == "linger"
        for event in env.repository.list_events()
    )

    # 入屋短回合：当面逼签/拉人两条递进，第 3 次推进 violent_force，不卡死
    fourth = env.talk.talk("player_default", "npc_suwan", "今天天气怎么样？")
    assert fourth is not None
    assert "按了手印" in fourth.scene_text and "门板" not in fourth.scene_text
    assert "门外" not in fourth.scene_text and "塌开" not in fourth.scene_text
    fifth = env.talk.talk("player_default", "npc_suwan", "今天天气怎么样？")
    assert fifth is not None
    assert "拽过苏晚" in fifth.scene_text
    sixth = env.talk.talk("player_default", "npc_suwan", "今天天气怎么样？")
    assert sixth is not None
    assert env.npc_state("npc_zhaotu")["stage"] == "violent_force"
    assert "赵屠在屋里" in sixth.scene_text
    assert "塌开" not in sixth.scene_text

    env2 = make_env(tmp_path / "generic")
    look = env2.story.apply_action("player_default", "look_around")
    assert look.ok is True and "灶台" in look.rule_text
    assert "砖缝" in look.rule_text
    assert env2.player_story()["flags"]["clue_stove_crack"] is True
    assert "狠踹一脚门板" in look.scene_text
    assert env2.player_story()["flags"]["delay_turns"] == 1
    listen = env2.story.apply_action("player_default", "listen_outside")
    assert listen.ok is True and "门外脚步" in listen.rule_text
    assert "后窗" in listen.rule_text
    assert env2.player_story()["flags"]["clue_window_unwatched"] is True
    assert "门闩咔啦裂开" in listen.scene_text
    assert env2.npc_state("npc_zhaotu")["stage"] == "debt_collection"
    assert env2.player_story()["flags"]["delay_turns"] == 2

    meditate = env2.story.apply_action("player_default", "meditate")
    assert meditate.ok is True
    assert "静不下心" in meditate.rule_text
    assert "破木门轰然塌开" in meditate.scene_text
    assert env2.npc_state("npc_zhaotu")["stage"] == "degrade_and_take"
    assert env2.player_story()["flags"]["door_broken"] is True
    protect = env2.story.apply_action("player_default", "protect_suwan")
    assert protect.ok is True
    assert env2.player_story()["flags"]["delay_turns"] == 0

    look_after = env2.story.apply_action("player_default", "look_around")
    assert look_after.ok is True and "破木门歪在一边" in look_after.rule_text
    assert "门板被踹得发颤" not in look_after.rule_text
    assert "按了手印" in look_after.scene_text and "踹" not in look_after.scene_text
    listen_after = env2.story.apply_action("player_default", "listen_outside")
    assert listen_after.ok is True and "门外" not in listen_after.rule_text
    assert "破木门" in listen_after.rule_text
    assert "塌开" not in listen_after.scene_text

    env3 = make_env(tmp_path / "talk_look")
    look_talk = env3.talk.talk("player_default", "npc_suwan", "环顾四周")
    assert look_talk is not None
    assert "狠踹一脚门板" in look_talk.scene_text
    assert look_talk.action_result is not None
    assert "狠踹一脚门板" not in look_talk.action_result.text


def test_suwan_plan_lines_and_hud_hint_do_not_spoil(tmp_path: Path) -> None:
    config = load_story()
    joined = "".join(str(line) for line in config["suwan"]["plan_lines"].values())
    assert "短刃" not in joined
    assert "毒草粉" not in joined and "毒草" not in joined
    env = make_env(tmp_path)
    worry = env.story.main_worry("npc_suwan")
    assert worry is not None
    assert "短刃" not in str(worry) and "毒草" not in str(worry)
    view = env.story.view("player_default")
    assert view is not None
    assert view.dilemma.hint
    assert "耐心" not in view.dilemma.hint


def test_identity_doubt_consequences_and_non_empty_reply(tmp_path: Path) -> None:
    """玩家质疑身份必须有世界后果，且任何输入都不得返回空回复。"""
    env = make_env(tmp_path, RecordingNarrator(""))
    res = env.talk.talk("player_default", "npc_suwan", "你谁啊，还让我帮你，我们很熟吗？")
    assert res is not None
    assert res.reply.strip()
    assert res.source in ("llm", "template", "rule", "fallback")
    assert res.intent == "identity_doubt"
    assert res.action_result is not None
    assert "后退半步" in res.action_result.text
    assert "残魂" in res.action_result.text and "三十灵石" in res.action_result.text
    assert "嗤笑" in res.action_result.text
    assert "连我都不认得了" in res.reply
    assert env.npc_state("npc_suwan")["suspicion"] == 30
    assert env.npc_state("npc_suwan")["trust"] == 55
    assert env.player_story()["known_facts"] == []
    assert any(e.type == "soul_echo" for e in env.repository.list_events())
    assert "狠踹一脚门板" in res.scene_text

    # 对其他人质疑身份也有反应，且不空回复
    zhao = env.talk.talk("player_default", "npc_zhaotu", "你是谁？")
    assert zhao is not None and zhao.reply.strip()
    assert zhao.action_result is not None and "戒备" in zhao.action_result.text

    # 「不认识她」仍属于交出苏晚规则，不被身份质疑误伤
    from app.modules.xiuxian.services.talk_intent import match_story_action

    assert match_story_action("npc_zhaotu", "你带走呗，反正我不认识她") == ("hand_over_suwan", {})


def test_probe_clues_and_face_slap_result_report(tmp_path: Path) -> None:
    """探查落可累积筹码 flag（不自动解锁底牌），打脸给出明确结果播报。"""
    env = make_env(tmp_path)
    look = env.story.apply_action("player_default", "look_around")
    assert look.ok is True
    assert look.rule_text.count("。") <= 3
    assert env.player_story()["flags"]["clue_stove_crack"] is True
    assert env.player_story()["known_facts"] == []

    survey = env.story.apply_action("player_default", "search_house", {"target": "survey"})
    assert survey.ok is True and "砖缝" in survey.rule_text
    assert env.player_story()["known_facts"] == []

    sleeve = env.story.apply_action("player_default", "probe_suwan_sleeve")
    assert sleeve.ok is True and "suwan_blade" in env.player_story()["known_facts"]
    assert env.player_story()["flags"]["clue_suwan_sleeve"] is True

    memory = env.story.apply_action("player_default", "recall_soul_memory")
    assert memory.ok is True and "zhaotu_rib_wound" in env.player_story()["known_facts"]
    assert env.player_story()["flags"]["clue_zhaotu_rib"] is True

    story = env.story._ensure_player("player_default")
    report = env.story._face_slap("player_default", story, 1, "test", "赵屠捂着左肋退开半步。")
    assert "挂了彩" in report and "没倒下" in report
    face_events = [e for e in env.repository.list_events() if e.type == "face_slap"]
    assert face_events and face_events[-1].payload["text"] == report


def test_narrate_stub_source_normalized_and_never_empty(tmp_path: Path) -> None:
    class StubSourceNarrator:
        source = "stub"

        def reply(self, *args, **kwargs):
            return "我护着你。"

    class EmptyNarrator:
        source = "llm"

        def reply(self, *args, **kwargs):
            return ""

    env = make_env(tmp_path, StubSourceNarrator())
    result = env.story.apply_action("player_default", "protect_suwan")
    assert result.ok is True
    assert result.source == "template"
    assert result.reply.strip()

    env2 = make_env(tmp_path / "empty", EmptyNarrator())
    result2 = env2.story.apply_action("player_default", "protect_suwan")
    assert result2.ok is True
    assert result2.source == "fallback"
    assert result2.reply.strip()
