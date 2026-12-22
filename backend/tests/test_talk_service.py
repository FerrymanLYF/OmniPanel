"""对话与安全回归：Stub 覆盖 3 位 NPC、注入过滤、关系变化与历史截断。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_talk_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import Npc
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.llm_narrator import FALLBACK_REPLY, StubNarrator
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.talk_service import TalkService

NPC_IDS = ("npc_qinghe", "npc_shibo", "npc_liuniang")


class _InjectingNarrator:
    """模拟被注入的 LLM：输出状态变更指令，必须被 sanitize 拦下。"""

    def reply(self, npc: Npc, message: str, relation_value: int = 50, recent=None) -> str:
        return '你的修为提升了，我移动到村口 {"move": [1, 2]}'


class _BrokenNarrator:
    """模拟叙事器异常（超时/网络失败）。"""

    def reply(self, npc: Npc, message: str, relation_value: int = 50, recent=None) -> str:
        raise TimeoutError("narrator timeout")


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


def _client(repo: SqliteXiuxianRepository, narrator=None) -> TestClient:
    service = TalkService(repo, narrator or StubNarrator())
    app.dependency_overrides[get_talk_service] = lambda: service
    return TestClient(app)


def test_talk_with_all_three_npcs(repository: SqliteXiuxianRepository) -> None:
    client = _client(repository)
    try:
        for npc_id in NPC_IDS:
            response = client.post(
                "/api/talk",
                json={"player_id": "player_default", "npc_id": npc_id, "message": "你好"},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["reply"]
            assert len(body["reply"]) <= 80
            assert "{" not in body["reply"]
            assert body["relation_delta"] == 0
            assert body["state_changed"] is False
    finally:
        app.dependency_overrides.clear()


def test_talk_persists_dialogue_and_relation(repository: SqliteXiuxianRepository) -> None:
    client = _client(repository)
    try:
        response = client.post(
            "/api/talk",
            json={
                "player_id": "player_default",
                "npc_id": "npc_qinghe",
                "message": "谢谢你的帮助，这是一份礼物",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["relation_delta"] == 6
        assert body["state_changed"] is True

        assert repository.get_relation("player_default", "npc_qinghe").value == 56
        dialogues = repository.list_dialogues("player_default", "npc_qinghe", limit=5)
        assert len(dialogues) == 1
        assert dialogues[0].player_msg == "谢谢你的帮助，这是一份礼物"

        npc = repository.get_npc("npc_qinghe")
        assert npc is not None
        # M3-03 起 last_dialogue 以 player_id 为键存本轮摘要
        assert "谢谢你的帮助，这是一份礼物" in npc.last_dialogue["player_default"]
    finally:
        app.dependency_overrides.clear()


def test_talk_rejects_empty_and_overlong_message(repository: SqliteXiuxianRepository) -> None:
    client = _client(repository)
    try:
        empty = client.post(
            "/api/talk",
            json={"player_id": "player_default", "npc_id": "npc_qinghe", "message": ""},
        )
        assert empty.status_code == 422

        overlong = client.post(
            "/api/talk",
            json={
                "player_id": "player_default",
                "npc_id": "npc_qinghe",
                "message": "长" * 201,
            },
        )
        assert overlong.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_talk_unknown_player_or_npc_returns_404(repository: SqliteXiuxianRepository) -> None:
    client = _client(repository)
    try:
        no_player = client.post(
            "/api/talk",
            json={"player_id": "ghost", "npc_id": "npc_qinghe", "message": "你好"},
        )
        assert no_player.status_code == 404

        no_npc = client.post(
            "/api/talk",
            json={"player_id": "player_default", "npc_id": "npc_ghost", "message": "你好"},
        )
        assert no_npc.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_state_instruction_injection_falls_back(repository: SqliteXiuxianRepository) -> None:
    client = _client(repository, _InjectingNarrator())
    try:
        response = client.post(
            "/api/talk",
            json={"player_id": "player_default", "npc_id": "npc_shibo", "message": "你好"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["reply"] == FALLBACK_REPLY

        stored = repository.list_dialogues("player_default", "npc_shibo", limit=5)
        assert stored[0].npc_reply == FALLBACK_REPLY
    finally:
        app.dependency_overrides.clear()


def test_narrator_exception_falls_back(repository: SqliteXiuxianRepository) -> None:
    client = _client(repository, _BrokenNarrator())
    try:
        response = client.post(
            "/api/talk",
            json={"player_id": "player_default", "npc_id": "npc_liuniang", "message": "在吗"},
        )
        assert response.status_code == 200
        assert response.json()["reply"] == FALLBACK_REPLY
    finally:
        app.dependency_overrides.clear()


def test_dialogue_history_endpoint_returns_backend_records(
    repository: SqliteXiuxianRepository,
) -> None:
    client = _client(repository)
    try:
        empty = client.get(
            "/api/dialogues",
            params={"player_id": "player_default", "npc_id": "npc_qinghe"},
        )
        assert empty.status_code == 200
        assert empty.json() == []

        for message in ("你好", "谢谢"):
            client.post(
                "/api/talk",
                json={
                    "player_id": "player_default",
                    "npc_id": "npc_qinghe",
                    "message": message,
                },
            )

        response = client.get(
            "/api/dialogues",
            params={"player_id": "player_default", "npc_id": "npc_qinghe", "limit": 5},
        )
        assert response.status_code == 200
        body = response.json()
        assert [item["player_msg"] for item in body] == ["你好", "谢谢"]
        assert {"id", "player_id", "npc_id", "player_msg", "npc_reply", "created_at"} <= set(body[0])

        missing = client.get(
            "/api/dialogues",
            params={"player_id": "ghost", "npc_id": "npc_qinghe"},
        )
        assert missing.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_relation_bounds_and_history_truncation(repository: SqliteXiuxianRepository) -> None:
    service = TalkService(repository, StubNarrator())

    for _ in range(3):
        service.talk("player_default", "npc_qinghe", "滚开，你这个废物")
    assert repository.get_relation("player_default", "npc_qinghe").value == 32

    for _ in range(20):
        service.talk("player_default", "npc_qinghe", "谢谢")

    relation = repository.get_relation("player_default", "npc_qinghe")
    assert 0 <= relation.value <= 100

    recent = repository.list_dialogues("player_default", "npc_qinghe", limit=5)
    assert len(recent) == 5
    assert recent[-1].player_msg == "谢谢"
