"""修仙模块地基测试：SQLite 建表、NPC 种子、叙事层防线与模块接口。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_npc_service
from app.main import app
from app.modules.xiuxian.models.xiuxian import (
    Dialogue,
    Npc,
    Player,
    Relation,
    WorldEvent,
)
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.llm_narrator import (
    FALLBACK_REPLY,
    StubNarrator,
    attitude_label,
    build_npc_prompt,
    get_narrator,
    sanitize,
)
from app.modules.xiuxian.services.npc_service import NpcService


def _make_repository(tmp_path: Path) -> SqliteXiuxianRepository:
    return SqliteXiuxianRepository(tmp_path / "world.db")


def test_schema_creates_world_tables_and_p1_columns(tmp_path: Path) -> None:
    _make_repository(tmp_path)
    with sqlite3.connect(tmp_path / "world.db") as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        npc_columns = {row[1] for row in connection.execute("PRAGMA table_info(npcs)")}
    assert {"players", "npcs", "relations", "dialogues", "world_events"} <= tables
    assert {"anchor_type", "last_materialized_at", "parents", "sect"} <= npc_columns


def test_seed_is_idempotent_and_nearby_filters_by_distance(tmp_path: Path) -> None:
    repository = _make_repository(tmp_path)
    service = NpcService(repository)
    service.ensure_seed()
    service.ensure_seed()

    npcs = service.list_npcs()
    assert len(npcs) == 5
    assert {npc.name for npc in npcs} == {"苏晚", "赵屠", "石伯", "赵大", "赵二"}

    player = Player(id="p1", name="林越", x=4, y=3)
    nearby_ids = {npc.id for npc in service.nearby(player, radius=2)}
    assert nearby_ids == {"npc_zhaotu"}


def test_repository_roundtrip_for_player_relation_dialogue_event(tmp_path: Path) -> None:
    repository = _make_repository(tmp_path)

    player = Player(id="p1", name="林越", x=1, y=2, realm="炼气一层")
    repository.save_player(player)
    saved_player = repository.get_player("p1")
    assert saved_player is not None
    assert (saved_player.name, saved_player.x, saved_player.y) == ("林越", 1, 2)

    relation = Relation(player_id="p1", npc_id="npc_qinghe", value=52, tags=["赠礼"])
    repository.save_relation(relation)
    assert repository.get_relation("p1", "npc_qinghe").value == 52
    assert repository.get_relation("p1", "npc_unknown").value == 50

    created = repository.add_dialogue(
        Dialogue(player_id="p1", npc_id="npc_qinghe", player_msg="谢谢", npc_reply="客气了")
    )
    assert created.id is not None and created.created_at
    dialogues = repository.list_dialogues("p1", "npc_qinghe")
    assert len(dialogues) == 1
    assert dialogues[0].player_msg == "谢谢"

    event = repository.add_event(
        WorldEvent(type="npc_move", payload={"npc": "npc_qinghe"})
    )
    assert event.id is not None
    stored = repository.list_events()[0]
    assert stored.payload["npc"] == "npc_qinghe"
    assert stored.payload["tick_seq"] == 0


def test_narrator_prompt_sanitize_and_stub_boundary() -> None:
    npc = Npc(
        id="npc_qinghe",
        name="青禾",
        role="丹房学徒",
        current_goal="守着丹炉等开炉",
        personality="话少，做事专注",
    )

    assert attitude_label(70) == "友善"
    assert attitude_label(30) == "冷漠"
    assert attitude_label(50) == "陌生"
    assert attitude_label(31) == "陌生"
    assert attitude_label(69) == "陌生"

    prompt = build_npc_prompt(npc, "丹炉还要多久？", relation_value=60, recent=["你：谢谢"])
    assert "青禾" in prompt and "守着丹炉等开炉" in prompt and "陌生" in prompt
    assert "眼前有危险时先催他保命" in prompt
    assert "绝不主动报出暗格" in prompt
    assert "不要拒绝回答" in prompt

    assert sanitize("") == FALLBACK_REPLY
    assert sanitize("你的修为提升了，我移动到村口") == FALLBACK_REPLY
    assert sanitize('{"move": [1, 2]}') == FALLBACK_REPLY
    assert sanitize("丹炉还有三刻开炉。") == "丹炉还有三刻开炉。"
    assert len(sanitize("长" * 200)) == 120

    reply = StubNarrator().reply(npc, "丹炉还要多久？", relation_value=55)
    assert reply != FALLBACK_REPLY
    assert "守着丹炉等开炉" in reply
    assert len(reply) <= 120

    assert isinstance(get_narrator("stub"), StubNarrator)
    with pytest.raises(ValueError):
        get_narrator("openai")


def test_xiuxian_api_routes_and_module_isolation(tmp_path: Path) -> None:
    repository = _make_repository(tmp_path)
    service = NpcService(repository)
    service.ensure_seed()
    app.dependency_overrides[get_npc_service] = lambda: service
    try:
        client = TestClient(app)
        assert client.get("/api/health").status_code == 200

        health = client.get("/api/xiuxian/health")
        assert health.status_code == 200
        body = health.json()
        assert body["module"] == "xiuxian"
        assert body["npc_count"] == 5

        npcs = client.get("/api/xiuxian/npcs")
        assert npcs.status_code == 200
        assert len(npcs.json()) == 5
        assert npcs.json()[0]["current_goal"]
    finally:
        app.dependency_overrides.clear()

    xiuxian_root = Path(__file__).resolve().parents[1] / "app" / "modules" / "xiuxian"
    sources = [
        path.read_text(encoding="utf-8")
        for path in xiuxian_root.rglob("*.py")
        if path.name != "__init__.py"
    ]
    assert sources
    assert all("app.modules.panel" not in source for source in sources)
