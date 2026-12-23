"""对话意图闭环、观察接口与人物事实边界回归。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_inspect_service
from app.main import app
from app.modules.xiuxian.dto.xiuxian_dto import ActionResultDTO
from app.modules.xiuxian.models.xiuxian import Npc
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.content_loader import load_npcs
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
from app.modules.xiuxian.services.talk_intent import match_talk_intent
from app.modules.xiuxian.services.talk_service import TalkService


class _BrokenNarrator:
    source = "llm"

    def reply(self, npc, message, relation_value=50, recent=None, action_result=None):
        raise TimeoutError("narrator timeout")


class _InjectingNarrator:
    source = "llm"

    def reply(self, npc, message, relation_value=50, recent=None, action_result=None):
        return '你的修为提升了 {"move": [1, 2]}'


class Env:
    def __init__(self, repository: SqliteXiuxianRepository, narrator=None) -> None:
        self.repository = repository
        self.events = EventService(repository)
        self.inventory = InventoryService(repository, self.events)
        self.inventory.sync_content()
        self.inventory.ensure_seed()
        self.quests = QuestService(repository, self.inventory, self.events)
        self.quests.sync_content()
        self.events.subscribe(self.quests.on_event)
        self.talk = TalkService(
            repository, narrator or StubNarrator(), self.events, self.quests
        )

    def quest(self, player_id: str, quest_id: str) -> dict:
        view = self.quests.view(player_id)
        assert view is not None
        return next(item for item in view["quests"] if item["quest_id"] == quest_id)


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


@pytest.fixture()
def env(repository: SqliteXiuxianRepository) -> Env:
    return Env(repository)


def test_match_talk_intent_rules() -> None:
    assert match_talk_intent("npc_liuniang", "柳娘，你需要我帮你干嘛？") is None
    assert match_talk_intent("npc_liuniang", "柳娘你在干嘛") is None
    assert match_talk_intent("npc_liuniang", "好嘞，这就干") is not None
    assert match_talk_intent("npc_liuniang", "我来帮你称药") is not None
    assert match_talk_intent("npc_liuniang", "搭把手") is not None
    assert match_talk_intent("npc_qinghe", "好嘞，这就干") is None
    assert match_talk_intent("npc_shibo", "我来帮你称药") is None
    assert match_talk_intent("npc_liuniang", "") is None


def test_talk_intent_full_loop(env: Env) -> None:
    repo = env.repository

    first = env.talk.talk("player_default", "npc_liuniang", "好嘞，这就干")
    assert first is not None
    assert first.intent == "help_liuniang_weigh_herbs"
    assert first.action_result is not None
    result = first.action_result
    assert result.progress == 1 and result.target == 3
    assert result.completed is False
    assert result.relation_delta == 2
    assert first.relation_delta == 2
    assert "关系 +2" in result.text and "进度 1/3" in result.text
    assert repo.get_relation("player_default", "npc_liuniang").value == 52
    assert env.quest("player_default", "quest_weigh_herbs")["status"] == "active"
    assert env.quest("player_default", "quest_weigh_herbs")["progress"] == 1

    second = env.talk.talk("player_default", "npc_liuniang", "我来帮你称药")
    assert second is not None and second.action_result is not None
    assert second.action_result.progress == 2
    assert second.action_result.completed is False
    assert repo.get_relation("player_default", "npc_liuniang").value == 54

    third = env.talk.talk("player_default", "npc_liuniang", "搭把手")
    assert third is not None and third.action_result is not None
    done = third.action_result
    assert done.progress == 3 and done.completed is True
    assert done.rewards.get("spirit_stones") == 5
    assert done.relation_delta == 5  # +2 意图 +3 任务奖励关系
    assert "完成" in done.text and "灵石 ×5" in done.text
    quest_entry = env.quest("player_default", "quest_weigh_herbs")
    assert quest_entry["status"] == "completed"
    assert repo.get_relation("player_default", "npc_liuniang").value == 59
    assert repo.get_player("player_default").spirit_stones == 105

    # 任务完成后继续说的话不再重复结算，也不额外加关系
    fourth = env.talk.talk("player_default", "npc_liuniang", "好嘞，这就干")
    assert fourth is not None
    assert fourth.action_result is None
    assert fourth.intent == ""
    assert fourth.relation_delta == 0
    assert repo.get_relation("player_default", "npc_liuniang").value == 59


def test_question_does_not_trigger_intent(env: Env) -> None:
    result = env.talk.talk("player_default", "npc_liuniang", "柳娘，你需要我帮你干嘛？")
    assert result is not None
    assert result.intent == ""
    assert result.action_result is None
    assert result.relation_delta == 0
    assert env.quest("player_default", "quest_weigh_herbs")["status"] == "available"
    assert env.quest("player_default", "quest_weigh_herbs")["progress"] == 0
    assert env.repository.get_relation("player_default", "npc_liuniang").value == 50


def test_action_settlement_survives_narrator_failure(
    repository: SqliteXiuxianRepository,
) -> None:
    for narrator in (_BrokenNarrator(), _InjectingNarrator()):
        env = Env(repository, narrator)
        result = env.talk.talk("player_default", "npc_liuniang", "好嘞，这就干")
        assert result is not None
        assert result.source == "fallback"
        assert result.reply != FALLBACK_REPLY
        assert "{" not in result.reply and "修为" not in result.reply
        assert result.action_result is not None
        assert result.action_result.progress >= 1
        assert result.intent == "help_liuniang_weigh_herbs"


def test_prompt_profile_and_action_result_constraints() -> None:
    npc = Npc(
        id="npc_qinghe",
        name="青禾",
        role="丹房学徒",
        personality="话少",
        current_goal="守着丹炉等开炉",
        realm="炼气一层",
        profile={"age": "十五六岁", "origin": "村东陈老三家的女儿"},
    )
    brief = ActionResultDTO(
        intent="help_liuniang_weigh_herbs",
        label="帮柳娘称药",
        quest_id="quest_weigh_herbs",
        quest_name="帮柳娘称药",
        progress=1,
        target=3,
        brief="玩家应下帮你称药，任务「帮柳娘称药」进度 1/3，关系 +2，继续。",
    ).brief
    prompt = build_npc_prompt(npc, "青禾是谁家的姑娘", 55, None, action_result={"brief": brief})
    assert "- age：十五六岁" in prompt
    assert "- origin：村东陈老三家的女儿" in prompt
    assert "只能使用上文给出的人物设定与状态" in prompt
    assert "不要编造具体人名、地名或数字" in prompt
    assert "先回答玩家这次具体问的事" in prompt
    assert "不要原样重复" in prompt
    assert "本轮规则结算" in prompt and brief in prompt


def test_npc_content_has_realm_and_profile() -> None:
    entries = {entry["id"]: entry for entry in load_npcs()}
    for npc_id in ("npc_qinghe", "npc_liuniang", "npc_shibo"):
        assert entries[npc_id]["realm"]
        assert isinstance(entries[npc_id]["profile"], dict)
        assert entries[npc_id]["profile"]
    assert "陈老三" in entries["npc_qinghe"]["profile"]["origin"]


def test_inspect_endpoint_returns_rule_facts(repository: SqliteXiuxianRepository) -> None:
    service = InspectService(repository)
    app.dependency_overrides[get_inspect_service] = lambda: service
    client = TestClient(app)
    try:
        response = client.get("/api/inspect/player_default/npc_liuniang")
        assert response.status_code == 200
        body = response.json()
        assert body["name"] == "柳娘"
        assert body["role"] == "药田管事"
        assert body["realm"] == "炼气一层"
        assert body["status_label"] == "状态正常"
        assert body["relation_value"] == 50
        assert body["attitude"] == "陌生"
        assert body["possession_eligible"] is False
        assert body["profile"]["origin"] == "外村嫁来新手村"
        joined = "".join(body["lines"])
        assert "柳娘，药田管事，炼气一层，状态正常。" in joined
        assert "清点今日采药收成" in joined
        assert "凝血草" in joined
        assert "对你的态度：陌生（50）" in joined
        assert "尚在人世，无法魂穿" in joined

        assert client.get("/api/inspect/player_default/npc_ghost").status_code == 404
        assert client.get("/api/inspect/ghost/npc_liuniang").status_code == 404

        npc = repository.get_npc("npc_qinghe")
        assert npc is not None
        npc.status = "dead"
        repository.save_npc(npc)
        dead = client.get("/api/inspect/player_default/npc_qinghe")
        assert dead.status_code == 200
        dead_body = dead.json()
        assert dead_body["status_label"] == "已经故去"
        assert "已经故去" in "".join(dead_body["lines"])
    finally:
        app.dependency_overrides.clear()
