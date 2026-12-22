"""M3-03 对话记忆测试：上下文连贯、玩家隔离、超长裁剪与摘要落库。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.modules.xiuxian.models.xiuxian import Dialogue, Player
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.content_loader import load_player
from app.modules.xiuxian.services.llm_narrator import StubNarrator
from app.modules.xiuxian.services.memory_service import (
    MEMORY_MAX_CHARS,
    build_memory_lines,
    summarize_turn,
    trim_lines,
)
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.talk_service import TalkService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


def _talk(repo: SqliteXiuxianRepository, player_id: str, message: str):
    return TalkService(repo, StubNarrator()).talk(
        player_id, "npc_qinghe", message
    )


def test_memory_keeps_recent_turns_in_order(
    repository: SqliteXiuxianRepository,
) -> None:
    _talk(repository, "player_default", "丹炉还要多久？")
    _talk(repository, "player_default", "我可以帮你添柴")

    lines = build_memory_lines(
        repository, "player_default", "npc_qinghe", "青禾"
    )
    assert len(lines) == 2
    assert "丹炉还要多久？" in lines[0]
    assert "我可以帮你添柴" in lines[1]


def test_memory_is_isolated_between_players(
    repository: SqliteXiuxianRepository,
) -> None:
    repository.save_player(
        Player(**load_player()).model_copy(update={"id": "player_b"})
    )
    _talk(repository, "player_default", "甲玩家的悄悄话")
    _talk(repository, "player_b", "乙玩家的问候")

    lines_a = build_memory_lines(repository, "player_default", "npc_qinghe", "青禾")
    lines_b = build_memory_lines(repository, "player_b", "npc_qinghe", "青禾")

    assert any("甲玩家的悄悄话" in line for line in lines_a)
    assert all("乙玩家的问候" not in line for line in lines_a)
    assert any("乙玩家的问候" in line for line in lines_b)
    assert all("甲玩家的悄悄话" not in line for line in lines_b)

    npc = repository.get_npc("npc_qinghe")
    assert npc is not None
    assert set(npc.last_dialogue) == {"player_default", "player_b"}


def test_memory_trimming_does_not_raise(
    repository: SqliteXiuxianRepository,
) -> None:
    for index in range(5):
        repository.add_dialogue(
            Dialogue(
                player_id="player_default",
                npc_id="npc_qinghe",
                player_msg=f"第{index}轮很长的问题" + "问" * 120,
                npc_reply="答" * 160,
            )
        )

    lines = build_memory_lines(
        repository, "player_default", "npc_qinghe", "青禾"
    )

    assert lines
    assert sum(len(line) for line in lines) <= MEMORY_MAX_CHARS
    assert "第4轮" in lines[-1]


def test_talk_returns_and_persists_memory_summary(
    repository: SqliteXiuxianRepository,
) -> None:
    result = _talk(repository, "player_default", "谢谢你的帮助")

    assert result is not None
    assert result.memory_summary.startswith("玩家「谢谢你的帮助」")
    assert len(result.memory_summary) <= 60

    npc = repository.get_npc("npc_qinghe")
    assert npc is not None
    assert npc.last_dialogue["player_default"] == result.memory_summary


def test_trim_lines_keeps_newest_lines() -> None:
    lines = ["旧" * 40, "中" * 40, "新" * 40]

    kept = trim_lines(lines, max_chars=100)

    assert kept == ["中" * 40, "新" * 40]
    assert summarize_turn("问", "答") == "玩家「问」→「答」"
