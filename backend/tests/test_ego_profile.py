"""原我（灵魂）档案测试：建卡读写、跳过默认、开场双线模板、偏离度与 prompt 分层。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_ego_service, get_story_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatService
from app.modules.xiuxian.services.dialogue_context import build_dialogue_context
from app.modules.xiuxian.services.ego_service import EgoService
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import StubNarrator, build_npc_prompt
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.possession_service import PossessionService
from app.modules.xiuxian.services.story_service import StoryService
from app.modules.xiuxian.services.talk_service import TalkService
from app.modules.xiuxian.services.world_reset_service import WorldResetService


@dataclass
class Env:
    repository: SqliteXiuxianRepository
    events: EventService
    story: StoryService
    talk: TalkService
    ego: EgoService


def make_env(tmp_path: Path) -> Env:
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
    talk = TalkService(repo, narrator, events, story)
    return Env(repo, events, story, talk, EgoService(repo))


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _save_zhang_san(env: Env):
    from app.modules.xiuxian.dto.xiuxian_dto import EgoUpdateRequestDTO

    return env.ego.save_profile(
        "player_default",
        EgoUpdateRequestDTO(
            ego_name="张三",
            past_life="法医",
            personality="谨慎",
            golden_finger="绝境直觉",
            entry_mode="soul_possess",
        ),
    )


def test_get_view_initial_profile_none_and_options_hide_look_line(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    view = env.ego.get_view("player_default")
    assert view is not None
    assert view.profile is None
    options = view.options
    assert [mode.key for mode in options.entry_modes] == ["soul_possess", "body_arrive"]
    assert [mode.enabled for mode in options.entry_modes] == [True, False]
    assert {item.key for item in options.professions} >= {"forensic", "medicine", "modern", "talker", "other"}
    assert options.personalities and options.golden_fingers
    dumped = view.model_dump()
    assert "look_line" not in str(dumped)
    assert env.ego.get_view("ghost") is None


def test_ego_api_save_get_and_rejections(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    app.dependency_overrides[get_ego_service] = lambda: env.ego
    app.dependency_overrides[get_story_service] = lambda: env.story
    client = TestClient(app)

    initial = client.get("/api/ego/player_default")
    assert initial.status_code == 200
    assert initial.json()["profile"] is None

    saved = client.put(
        "/api/ego/player_default",
        json={
            "ego_name": "张三",
            "past_life": "法医",
            "personality": "谨慎",
            "golden_finger": "绝境直觉",
            "entry_mode": "soul_possess",
        },
    )
    assert saved.status_code == 200
    profile = saved.json()["profile"]
    assert profile["ego_name"] == "张三"
    assert profile["past_life"] == "法医"
    assert profile["golden_finger"] == "绝境直觉"
    assert profile["skipped"] is False

    fetched = client.get("/api/ego/player_default").json()
    assert fetched["profile"]["ego_name"] == "张三"
    assert env.repository.get_player_ego("player_default")["ego_name"] == "张三"
    # 只存 player_ego，不写 golden_fingers 表
    assert env.repository.list_golden_fingers("player_default") == []

    rejected_mode = client.put(
        "/api/ego/player_default",
        json={"ego_name": "张三", "entry_mode": "body_arrive"},
    )
    assert rejected_mode.status_code == 400

    too_long = client.put(
        "/api/ego/player_default",
        json={"ego_name": "一二三四五六七八九十甲乙丙"},
    )
    assert too_long.status_code == 400

    assert client.get("/api/ego/ghost").status_code == 404
    assert client.put("/api/ego/ghost", json={"ego_name": "张三"}).status_code == 404


def test_skip_and_empty_fields_write_default_ego(tmp_path: Path) -> None:
    from app.modules.xiuxian.dto.xiuxian_dto import EgoUpdateRequestDTO

    env = make_env(tmp_path)
    skipped = env.ego.save_profile("player_default", EgoUpdateRequestDTO(skip=True))
    assert skipped.profile is not None
    assert skipped.profile.skipped is True
    assert skipped.profile.ego_name == "无名客"
    assert skipped.profile.past_life == "现代人"

    empty = env.ego.save_profile("player_default", EgoUpdateRequestDTO(ego_name="  "))
    assert empty.profile is not None
    assert empty.profile.skipped is True
    assert empty.profile.golden_finger == "未觉醒"

    partial = env.ego.save_profile(
        "player_default", EgoUpdateRequestDTO(ego_name="李四", past_life="程序员")
    )
    assert partial.profile is not None
    assert partial.profile.skipped is False
    assert partial.profile.ego_name == "李四"
    assert partial.profile.personality == "谨慎"


def test_opening_beats_render_ego_placeholders(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    default_view = env.story.view("player_default")
    assert default_view is not None
    for beat in default_view.opening["beats"]:
        assert "{" not in beat["text"] and "}" not in beat["text"]
    assert "无名客" in default_view.opening["beats"][0]["text"]

    _save_zhang_san(env)
    view = env.story.view("player_default")
    assert view is not None
    beats = view.opening["beats"]
    assert [beat["id"] for beat in beats][0] == "op_ego"
    assert [beat["id"] for beat in beats][-1] == "op_shell"
    ego_text = beats[0]["text"]
    assert "张三" in ego_text and "法医" in ego_text and "绝境直觉" in ego_text
    assert "{" not in ego_text
    assert "张三" in beats[-1]["text"]
    assert view.debug["ego"]["ego_name"] == "张三"
    assert view.debug["ego"]["profession_key"] == "forensic"


def test_identity_doubt_accumulates_deviation(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    _save_zhang_san(env)
    result = env.talk.talk("player_default", "npc_suwan", "你是谁，我们很熟吗？")
    assert result is not None
    assert result.intent == "identity_doubt"
    story = env.repository.get_story_player("player_default") or {}
    assert story["deviation"] == 10
    assert env.repository.get_story_npc("npc_suwan")["suspicion"] == 30

    # 多次质疑累计并逼近反扑阈值
    for _ in range(5):
        env.story.apply_identity_doubt("player_default", "npc_zhaotu", "你到底是谁？")
    story = env.repository.get_story_player("player_default") or {}
    assert story["deviation"] == 60


def test_dialogue_context_and_prompt_carry_ego_layers(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    _save_zhang_san(env)
    ctx = build_dialogue_context(
        env.repository, "player_default", "npc_suwan", story_service=env.story
    )
    player = ctx["player"]
    assert player["ego"]["name"] == "张三"
    assert player["ego"]["past_life"] == "法医"
    assert player["ego"]["profession_hint"] == "习惯观察细节与痕迹"
    assert player["deviation"] == 0
    assert player["deviation_band"] == "低"
    # 既有顶层键保持不变
    for key in ("stage", "stage_label", "ending", "known_facts"):
        assert key in ctx

    prompt = build_npc_prompt(
        env.repository.get_npc("npc_suwan"),
        "你好",
        relation_value=50,
        story_context=ctx,
    )
    assert "不知道他体内换了一个叫「张三」的外来灵魂" in prompt
    assert "偏离原主" in prompt
    assert "低=正常" in prompt
    assert "known_facts" not in prompt
    assert "法医/猎户" not in prompt  # 只给导演信息，不泄露职业选项表


def test_look_around_adds_profession_line_without_unlocking_facts(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    _save_zhang_san(env)
    result = env.story.apply_action("player_default", "look_around")
    assert result.ok is True
    assert "像在查验什么" in result.rule_text
    assert (env.repository.get_story_player("player_default") or {})["known_facts"] == []

    app.dependency_overrides[get_story_service] = lambda: env.story
    view = env.story.view("player_default")
    assert view is not None
    assert view.known_facts == []


def test_world_reset_clears_player_ego(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    _save_zhang_san(env)
    assert env.repository.get_player_ego("player_default") is not None

    WorldResetService(env.repository, env.events).reset()
    assert env.repository.get_player_ego("player_default") is None
    view = env.ego.get_view("player_default")
    assert view is not None
    assert view.profile is None
