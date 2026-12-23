"""M3-06 任务与进度测试：状态机、事件驱动进度、奖励结算、超时失败与接口契约。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_quest_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import Quest
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.quest_service import QuestError, QuestService
from app.modules.xiuxian.services.talk_service import TalkService
from app.modules.xiuxian.services.trade_service import TradeService


class Env:
    """共享同一 EventService 的服务集合，保证事件驱动链路与生产一致。"""

    def __init__(self, repository: SqliteXiuxianRepository) -> None:
        self.repository = repository
        self.events = EventService(repository)
        self.inventory = InventoryService(repository, self.events)
        self.inventory.sync_content()
        self.inventory.ensure_seed()
        self.trade = TradeService(repository, self.inventory, self.events)
        self.trade.sync_content()
        self.quests = QuestService(repository, self.inventory, self.events)
        self.quests.sync_content()
        self.events.subscribe(self.quests.on_event)
        self.moves = MoveService(repository, self.events)
        self.talk = TalkService(repository, StubNarrator(), self.events)

    def quest_status(self, player_id: str, quest_id: str) -> dict:
        view = self.quests.view(player_id)
        assert view is not None
        return next(item for item in view["quests"] if item["quest_id"] == quest_id)

    def event_types(self) -> list[str]:
        return [event.type for event in self.repository.list_events()]


@pytest.fixture()
def env(tmp_path: Path) -> Env:
    repository = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repository).ensure_seed()
    return Env(repository)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_accept_progress_and_report(env: Env) -> None:
    accepted = env.quests.accept("player_default", "quest_greet_qinghe")
    assert accepted is not None
    assert accepted["status"] == "active"
    assert accepted["progress"] == 0 and accepted["target"] == 1

    env.talk.talk("player_default", "npc_qinghe", "青禾你好")

    entry = env.quest_status("player_default", "quest_greet_qinghe")
    assert entry["progress"] == 1
    assert entry["can_report"] is True

    result = env.quests.report("player_default", "quest_greet_qinghe")
    assert result is not None
    assert result["quest"]["status"] == "completed"
    assert result["rewards"]["spirit_stones"] == 5
    assert result["rewards"]["relation_value"] == 52

    player = env.repository.get_player("player_default")
    assert player is not None and player.spirit_stones == 105
    assert env.repository.get_relation("player_default", "npc_qinghe").value == 52
    assert env.event_types() == [
        "quest_accept",
        "talk",
        "quest_progress",
        "quest_complete",
    ]


def test_illegal_transitions_are_rejected(env: Env) -> None:
    with pytest.raises(QuestError):
        env.quests.report("player_default", "quest_greet_qinghe")

    env.quests.accept("player_default", "quest_greet_qinghe")
    with pytest.raises(QuestError):
        env.quests.accept("player_default", "quest_greet_qinghe")
    with pytest.raises(QuestError):
        env.quests.report("player_default", "quest_greet_qinghe")

    with pytest.raises(QuestError):
        env.quests.accept("player_default", "quest_not_exist")

    env.talk.talk("player_default", "npc_qinghe", "打扰了")
    env.quests.report("player_default", "quest_greet_qinghe")
    with pytest.raises(QuestError):
        env.quests.accept("player_default", "quest_greet_qinghe")
    with pytest.raises(QuestError):
        env.quests.report("player_default", "quest_greet_qinghe")


def test_prerequisite_blocks_accept(env: Env) -> None:
    with pytest.raises(QuestError):
        env.quests.accept("player_default", "quest_patrol_village")

    assert (
        env.quest_status("player_default", "quest_patrol_village")["can_accept"]
        is False
    )

    env.quests.accept("player_default", "quest_greet_qinghe")
    env.talk.talk("player_default", "npc_qinghe", "你好")
    env.quests.report("player_default", "quest_greet_qinghe")

    assert (
        env.quest_status("player_default", "quest_patrol_village")["can_accept"]
        is True
    )


def test_progress_counts_only_matching_events(env: Env) -> None:
    env.quests.accept("player_default", "quest_greet_qinghe")
    env.talk.talk("player_default", "npc_qinghe", "你好")
    env.quests.report("player_default", "quest_greet_qinghe")

    env.quests.accept("player_default", "quest_patrol_village")
    for _ in range(3):
        env.moves.move("player_default", 1, 0)
    assert env.quest_status("player_default", "quest_patrol_village")["progress"] == 3

    env.quests.accept("player_default", "quest_gift_liuniang")
    env.trade.trade(
        "player_default", "npc_liuniang", "item_heal_pill", 1, "buy"
    )
    assert env.quest_status("player_default", "quest_gift_liuniang")["progress"] == 0

    env.trade.trade(
        "player_default", "npc_liuniang", "item_spirit_herb", 1, "gift"
    )
    assert env.quest_status("player_default", "quest_gift_liuniang")["progress"] == 1

    result = env.quests.report("player_default", "quest_gift_liuniang")
    assert result is not None
    assert result["rewards"]["items"] == [
        {"item_id": "item_heal_pill", "quantity": 1}
    ]
    # 初始 2 颗 + 买入 1 颗 + 任务奖励 1 颗
    entry = env.repository.get_inventory_entry("player_default", "item_heal_pill")
    assert entry is not None and entry.quantity == 4


def test_limited_quest_fails_after_deadline(env: Env) -> None:
    env.repository.upsert_quest(
        Quest(
            id="quest_timed",
            name="限时试炼",
            description="两个节拍内完成一次对话",
            giver_npc_id="npc_qinghe",
            objective={"event_type": "talk", "npc_id": "npc_qinghe", "count": 1},
            rewards={"spirit_stones": 1},
            time_limit_ticks=1,
        )
    )
    env.repository.set_state("tick_seq", "10")
    env.quests.accept("player_default", "quest_timed")

    env.repository.set_state("tick_seq", "11")
    entry = env.quest_status("player_default", "quest_timed")
    assert entry["status"] == "failed"
    assert "quest_fail" in env.event_types()

    with pytest.raises(QuestError):
        env.quests.report("player_default", "quest_timed")


def test_quest_api_contract(env: Env) -> None:
    app.dependency_overrides[get_quest_service] = lambda: env.quests
    client = TestClient(app)

    view = client.get("/api/quests/player_default")
    assert view.status_code == 200
    body = view.json()
    assert body["player_id"] == "player_default"
    assert len(body["quests"]) == 4
    assert {"quest_id", "status", "progress", "target", "can_report"} <= set(
        body["quests"][0]
    )

    assert client.get("/api/quests/player_unknown").status_code == 404

    accepted = client.post(
        "/api/quests/accept",
        json={"player_id": "player_default", "quest_id": "quest_greet_qinghe"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "active"

    assert (
        client.post(
            "/api/quests/accept",
            json={"player_id": "player_default", "quest_id": "quest_greet_qinghe"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/quests/report",
            json={"player_id": "player_default", "quest_id": "quest_greet_qinghe"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/quests/accept",
            json={"player_id": "player_default", "quest_id": "quest_unknown"},
        ).status_code
        == 400
    )
