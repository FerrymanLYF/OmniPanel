"""M3-01 tick 加固测试：tick_seq 单调、单 NPC 故障隔离、启动补偿最多一次、重启恢复。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.modules.xiuxian.models.xiuxian import Npc
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.scheduler_state import SchedulerState
from app.modules.xiuxian.services.tick_service import TickService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


class _FailingNpcRepository(SqliteXiuxianRepository):
    """种子落库后开启故障注入，模拟单个 NPC 写库失败，用于验证故障隔离。"""

    fail_npc_id: str | None = None

    def save_npc(self, npc: Npc) -> None:
        if self.fail_npc_id is not None and npc.id == self.fail_npc_id:
            raise RuntimeError("模拟单 NPC 写入失败")
        super().save_npc(npc)


def test_tick_seq_is_monotonic_without_duplicates(
    repository: SqliteXiuxianRepository,
) -> None:
    service = TickService(repository)
    produced = []
    for _ in range(20):
        produced.extend(service.run_tick())

    assert len(produced) == 100  # 20 轮 × 5 位 NPC
    seqs = [event.payload["tick_seq"] for event in produced]
    assert seqs == sorted(seqs)
    assert set(seqs) == set(range(1, 21))
    assert all(seqs.count(seq) == 5 for seq in set(seqs))

    stored = repository.list_events(since=0)
    assert len(stored) == 100
    assert [event.id for event in stored] == sorted(event.id for event in stored)


def test_single_npc_failure_does_not_break_tick(tmp_path: Path) -> None:
    repo = _FailingNpcRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    repo.fail_npc_id = "npc_suwan"

    events = TickService(repo).run_tick()

    assert len(events) == 4  # 苏晚失败被跳过，其余四位 NPC 正常产出事件
    assert {event.payload["npc_id"] for event in events} == {
        "npc_zhaotu",
        "npc_shibo",
        "npc_zhaoda",
        "npc_zhaoer",
    }
    assert SchedulerState(repo).current_tick() == 1


def test_startup_compensation_runs_at_most_once(
    repository: SqliteXiuxianRepository,
) -> None:
    state = SchedulerState(repository)
    assert state.claim_startup_compensation() is True
    assert state.claim_startup_compensation() is False


def test_tick_state_survives_repository_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "world.db"
    first = SqliteXiuxianRepository(db_path)
    NpcService(first).ensure_seed()
    TickService(first).run_tick()
    TickService(first).run_tick()

    restarted = SqliteXiuxianRepository(db_path)
    assert SchedulerState(restarted).current_tick() == 2
    assert len(restarted.list_events(since=0)) == 10
