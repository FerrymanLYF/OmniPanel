"""统一 NPC 对话上下文测试：所有 NPC 共享场景事实、按说话人隔离私有状态、历史可拼接。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatService
from app.modules.xiuxian.services.dialogue_context import (
    build_dialogue_context,
    build_scene_event_lines,
)
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import StubNarrator, build_npc_prompt, template_reply
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.possession_service import PossessionService
from app.modules.xiuxian.services.story_service import StoryService
from app.modules.xiuxian.services.talk_service import TalkService

ALL_NPC_IDS = ("npc_suwan", "npc_zhaotu", "npc_shibo", "npc_zhaoda", "npc_zhaoer")


class RecordingNarrator:
    source = "llm"

    def __init__(self, reply_text: str = "我听着呢。") -> None:
        self.reply_text = reply_text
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
                "relation_value": relation_value,
                "recent": list(recent or []),
                "action_result": action_result,
                "story_context": story_context,
            }
        )
        return self.reply_text


@dataclass
class Env:
    repository: SqliteXiuxianRepository
    events: EventService
    story: StoryService
    talk: TalkService
    narrator: object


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
    return Env(repo, events, story, talk, active_narrator)


def test_dialogue_context_isolated_per_npc_and_shared_scene(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    for npc_id in ALL_NPC_IDS:
        ctx = build_dialogue_context(
            env.repository, "player_default", npc_id, story_service=env.story
        )
        assert ctx["speaker"]["npc_id"] == npc_id
        assert ctx["speaker"]["relation_to_player"]
        assert ctx["player"]["name"] == "陈平"
        assert "陈平" in ctx["player"]["identity"]
        assert ctx["scene"]["location_id"] == "home"
        assert ctx["scene"]["zhaotu_zone"] == "outside"
        assert ctx["scene"]["door_broken"] is False
        assert any(person["name"] == "赵屠" for person in ctx["scene"]["people"])
        assert set(ctx["speaker_state"]) == {"goal", "attitude", "mood"}
        # 不再输出旧版扁平跨 NPC 字段
        for legacy_key in ("pressure", "suwan_trust", "shibo_stance", "soul_sync"):
            assert legacy_key not in ctx
        prompt = build_npc_prompt(
            env.repository.get_npc(npc_id),
            "你好",
            relation_value=50,
            story_context=ctx,
        )
        assert "苏晚当前态度" not in prompt
        assert "石伯当前立场" not in prompt
        assert "残魂低语" not in prompt
        assert "/100" not in prompt
        assert ctx["speaker"]["relation_to_player"] in prompt

    zhaotu_ctx = build_dialogue_context(
        env.repository, "player_default", "npc_zhaotu", story_service=env.story
    )
    zhaotu_prompt = build_npc_prompt(
        env.repository.get_npc("npc_zhaotu"),
        "你说什么",
        relation_value=30,
        story_context=zhaotu_ctx,
    )
    assert "陈平是你上门讨债的欠债人" in zhaotu_prompt
    assert "陈平的妻子" not in zhaotu_prompt


def test_scene_door_state_event_history_and_whitelist(tmp_path: Path) -> None:
    narrator = RecordingNarrator()
    env = make_env(tmp_path, narrator)
    for _ in range(4):
        result = env.talk.talk("player_default", "npc_suwan", "今天天气怎么样？")
        assert result is not None

    ctx = build_dialogue_context(
        env.repository, "player_default", "npc_suwan", story_service=env.story
    )
    assert ctx["scene"]["stage"] == "degrade_and_take"
    assert ctx["scene"]["door_broken"] is True
    assert ctx["scene"]["zhaotu_zone"] == "inside"
    zhaotu = next(person for person in ctx["scene"]["people"] if person["name"] == "赵屠")
    assert zhaotu["where"] == "屋里"
    assert "赵屠已经破门闯进屋里" in ctx["scene"]["situation"]

    events = ctx["history"]["scene_events"]
    assert any("破木门被一脚踹开" in item for item in events)
    assert len(events) == len(set(events))
    assert ctx["history"]["last_summary"]
    prompt = build_npc_prompt(
        env.repository.get_npc("npc_suwan"),
        "现在怎么办",
        relation_value=60,
        story_context=ctx,
        recent=["玩家：今天天气怎么样？"],
    )
    assert "门板：已被踹破；赵屠已经带人闯进屋里" in prompt
    assert "赵屠已经破门闯进屋里" in prompt
    assert "赵屠就在门外" not in prompt
    assert "最近你们的对话（按时间顺序）：" in prompt
    assert "玩家：今天天气怎么样？" in prompt

    # 内部/私密事件不得进入 NPC 共享场景记忆；连续重复文本去重
    env.events.emit(
        "zhaotu_warning",
        {"npc_id": "npc_zhaotu", "stage": "violent_force", "text": "重复的公开警告"},
        player_id=None,
    )
    env.events.emit(
        "zhaotu_warning",
        {"npc_id": "npc_zhaotu", "stage": "violent_force", "text": "重复的公开警告"},
        player_id=None,
    )
    env.events.emit(
        "soul_echo",
        {"npc_id": "npc_suwan", "text": "只有陈平能听见的残魂低语"},
        player_id="player_default",
    )
    env.events.emit(
        "npc_move",
        {"npc_id": "npc_zhaotu", "text": "内部移动事件"},
        player_id="player_default",
    )
    lines = build_scene_event_lines(env.repository, "player_default")
    assert lines.count("重复的公开警告") == 1
    assert all("残魂低语" not in line and "内部移动" not in line for line in lines)


def test_action_branch_receives_recent_dialogue_and_context(tmp_path: Path) -> None:
    narrator = RecordingNarrator()
    env = make_env(tmp_path, narrator)
    first = env.talk.talk("player_default", "npc_zhaotu", "你好")
    assert first is not None
    assert narrator.calls[-1]["recent"] == []
    assert narrator.calls[-1]["story_context"]["speaker"]["npc_id"] == "npc_zhaotu"

    action = env.talk.talk("player_default", "npc_zhaotu", "一文不给")
    assert action is not None and action.intent == "refuse"
    call = narrator.calls[-1]
    assert call["message"].startswith("（刚刚发生：")
    assert any("你好" in line for line in call["recent"])
    assert call["story_context"]["speaker"]["npc_id"] == "npc_zhaotu"
    assert call["story_context"]["history"]["last_summary"]
    assert call["story_context"]["history"].get("current_action")


def test_template_reply_uses_current_scene_and_no_worry_quote_leak(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    npc = env.repository.get_npc("npc_suwan")
    npc_zhaotu = env.repository.get_npc("npc_zhaotu")
    outside_ctx = build_dialogue_context(
        env.repository, "player_default", "npc_suwan", story_service=env.story
    )
    outside_reply = template_reply(npc, "你多大了", 50, story_context=outside_ctx)
    assert "赵屠就在门外" in outside_reply

    # 推到破门入屋后，兜底模板不得再说“外头/门外”
    for _ in range(4):
        env.talk.talk("player_default", "npc_suwan", "今天天气怎么样？")
    inside_ctx = build_dialogue_context(
        env.repository, "player_default", "npc_suwan", story_service=env.story
    )
    inside_reply = template_reply(npc, "你多大了", 50, story_context=inside_ctx)
    assert "赵屠就在屋里" in inside_reply
    assert "外头" not in inside_reply and "门外" not in inside_reply

    # 规则结算兜底不再把挂念/阶段台词中的「」原话当 NPC 回复
    leaky_worry = {"title": "逼债", "hint": "赵屠咧嘴一笑：「一天不够，再陪三天！」"}
    action_reply = template_reply(
        npc_zhaotu,
        "（刚刚发生：玩家一文不给）",
        50,
        action_result={"brief": "玩家拒绝交钱"},
        worry=leaky_worry,
        story_context=inside_ctx,
    )
    assert "再陪三天" not in action_reply
    assert "这事我记下了" in action_reply
