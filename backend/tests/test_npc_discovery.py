"""渐进式 NPC 认知阶段回归：未相识 / 初识 / 观察过、按玩家隔离与可观察形貌。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_inspect_service, get_player_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import Player
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.inspect_service import InspectService
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.player_service import PlayerService
from app.modules.xiuxian.services.talk_service import TalkService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


def _discovery(player_service: PlayerService, player_id: str = "player_default") -> dict[str, str]:
    view = player_service.build_view(player_id)
    assert view is not None
    return {npc.id: npc.discovery for npc in view.nearby_npcs}


def test_discovery_none_then_met_then_observed(repository: SqliteXiuxianRepository) -> None:
    player_service = PlayerService(repository)
    talk = TalkService(repository, StubNarrator())
    inspect = InspectService(repository)

    assert _discovery(player_service) == {
        "npc_liuniang": "none",
        "npc_qinghe": "none",
        "npc_shibo": "none",
    }

    result = talk.talk("player_default", "npc_liuniang", "你好")
    assert result is not None
    assert _discovery(player_service)["npc_liuniang"] == "met"
    assert _discovery(player_service)["npc_qinghe"] == "none"

    detail = inspect.inspect("player_default", "npc_liuniang")
    assert detail is not None
    assert detail.observed is True
    assert detail.appearance["gender"] == "女"
    assert "靛蓝围裙" in detail.appearance["attire"]
    assert "面相和善" in detail.appearance["features"]
    joined = "".join(detail.lines)
    assert "她看起来是位女子，穿着靛蓝围裙" in joined
    assert _discovery(player_service)["npc_liuniang"] == "observed"
    assert _discovery(player_service)["npc_qinghe"] == "none"

    # 已观察后再交谈不会回退
    assert talk.talk("player_default", "npc_liuniang", "你在忙什么") is not None
    assert _discovery(player_service)["npc_liuniang"] == "observed"
    # 重复观察幂等
    again = inspect.inspect("player_default", "npc_liuniang")
    assert again is not None and again.appearance == detail.appearance
    assert _discovery(player_service)["npc_liuniang"] == "observed"


def test_observation_first_unlocks_observed_directly(
    repository: SqliteXiuxianRepository,
) -> None:
    player_service = PlayerService(repository)
    detail = InspectService(repository).inspect("player_default", "npc_shibo")
    assert detail is not None
    assert detail.appearance["gender"] == "男"
    assert _discovery(player_service)["npc_shibo"] == "observed"
    assert "他看起来是位男子，穿着深褐短打" in "".join(detail.lines)


def test_discovery_is_isolated_per_player(repository: SqliteXiuxianRepository) -> None:
    repository.save_player(Player(id="player_b", name="乙修士"))
    talk = TalkService(repository, StubNarrator())
    inspect = InspectService(repository)
    assert talk.talk("player_default", "npc_qinghe", "你好") is not None
    assert inspect.inspect("player_default", "npc_qinghe") is not None

    player_service = PlayerService(repository)
    assert _discovery(player_service, "player_default")["npc_qinghe"] == "observed"
    assert _discovery(player_service, "player_b")["npc_qinghe"] == "none"


def test_inspect_dead_npc_keeps_appearance(repository: SqliteXiuxianRepository) -> None:
    npc = repository.get_npc("npc_qinghe")
    assert npc is not None
    npc.status = "dead"
    repository.save_npc(npc)
    detail = InspectService(repository).inspect("player_default", "npc_qinghe")
    assert detail is not None
    assert detail.status_label == "已经故去"
    assert detail.appearance["attire"].startswith("洗得发白的青色布衣")
    assert "已经故去" in detail.lines[0]


def test_player_and_inspect_api_contract(repository: SqliteXiuxianRepository) -> None:
    player_service = PlayerService(repository)
    inspect_service = InspectService(repository)
    app.dependency_overrides[get_player_service] = lambda: player_service
    app.dependency_overrides[get_inspect_service] = lambda: inspect_service
    client = TestClient(app)
    try:
        nearby = {
            npc["id"]: npc["discovery"]
            for npc in client.get("/api/player/player_default").json()["nearby_npcs"]
        }
        assert nearby == {
            "npc_liuniang": "none",
            "npc_qinghe": "none",
            "npc_shibo": "none",
        }

        response = client.get("/api/inspect/player_default/npc_liuniang")
        assert response.status_code == 200
        body = response.json()
        assert body["observed"] is True
        assert body["appearance"]["gender"] == "女"
        assert body["appearance"]["attire"]
        assert body["appearance"]["features"]

        after = {
            npc["id"]: npc["discovery"]
            for npc in client.get("/api/player/player_default").json()["nearby_npcs"]
        }
        assert after["npc_liuniang"] == "observed"
    finally:
        app.dependency_overrides.clear()
