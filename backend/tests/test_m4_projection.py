"""M4-06 投影测试：面板同时给出修炼、战斗与魂穿状态。"""

from __future__ import annotations

from pathlib import Path

from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.combat_service import CombatService
from app.modules.xiuxian.services.cultivation_service import CultivationService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.panel_projection_service import PanelProjectionService
from app.modules.xiuxian.services.possession_service import PossessionService


def _repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    service = NpcService(repo)
    service.ensure_seed()
    service.sync_stats()
    return repo


def _projection(repo: SqliteXiuxianRepository) -> PanelProjectionService:
    return PanelProjectionService(
        repo,
        None,
        CultivationService(repo),
        CombatService(repo),
        PossessionService(repo),
    )


def test_projection_reports_cultivation(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    CultivationService(repo).train("player_default")

    projection = _projection(repo).project("player_default")
    assert projection is not None
    assert projection.cultivation is not None
    assert projection.cultivation.cultivation == 17
    assert projection.cultivation.next_realm == "炼气二层"
    assert projection.possession_state == "native"
    assert projection.combat is None
    assert projection.golden_fingers == []


def test_projection_reports_active_combat(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    CombatService(repo).start("player_default", "npc_qinghe", seed=42)

    projection = _projection(repo).project("player_default")
    assert projection is not None
    assert projection.combat is not None
    assert projection.combat.status == "active"
    assert projection.combat.npc_id == "npc_qinghe"


def test_projection_reports_possession_state(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    repo.set_state("tick_seq", "10")
    combat = CombatService(repo)
    combat.start("player_default", "npc_qinghe", seed=42)
    for _ in range(40):
        view = combat.act("player_default", "attack")
        if view is not None and view["finished"]:
            break

    PossessionService(repo).enter("player_default", "npc_qinghe", seed=5)

    projection = _projection(repo).project("player_default")
    assert projection is not None
    assert projection.possession_state == "takeover"
    assert projection.possession is not None
    assert projection.possession.npc_id == "npc_qinghe"
