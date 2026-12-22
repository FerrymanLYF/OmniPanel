"""关系规则测试矩阵：关键词增量、边界裁剪、态度标签与玩家隔离。"""

from __future__ import annotations

from pathlib import Path

from app.modules.xiuxian.models.xiuxian import Relation
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.relation_service import (
    MAX_VALUE,
    MIN_VALUE,
    RelationService,
    clamp_value,
    compute_relation_delta,
)


def _repo(tmp_path: Path) -> SqliteXiuxianRepository:
    return SqliteXiuxianRepository(tmp_path / "world.db")


def test_compute_relation_delta_by_keywords() -> None:
    assert compute_relation_delta("谢谢你的帮助") == 4
    assert compute_relation_delta("多谢，这是一份礼物") == 4
    assert compute_relation_delta("滚开，你这个废物") == -6
    assert compute_relation_delta("今天天气不错") == 0
    assert compute_relation_delta("") == 0


def test_clamp_value_bounds() -> None:
    assert clamp_value(-10) == MIN_VALUE
    assert clamp_value(0) == MIN_VALUE
    assert clamp_value(100) == MAX_VALUE
    assert clamp_value(120) == MAX_VALUE
    assert clamp_value(55) == 55


def test_apply_delta_clips_and_updates_attitude_tag(tmp_path: Path) -> None:
    repository = _repo(tmp_path)
    service = RelationService(repository)

    relation = service.apply_delta("p1", "npc_qinghe", 20)
    assert relation.value == 70
    assert relation.tags == ["友善"]

    relation = service.apply_delta("p1", "npc_qinghe", -100)
    assert relation.value == 0
    assert relation.tags == ["冷漠"]

    relation = service.apply_delta("p1", "npc_qinghe", 200)
    assert relation.value == 100
    assert relation.tags == ["友善"]


def test_repeated_dialogue_accumulates_and_persists(tmp_path: Path) -> None:
    repository = _repo(tmp_path)
    service = RelationService(repository)

    for _ in range(3):
        service.apply_delta("p1", "npc_shibo", 2)

    reloaded = repository.get_relation("p1", "npc_shibo")
    assert reloaded.value == 56
    assert reloaded.tags == ["陌生"]


def test_players_are_isolated(tmp_path: Path) -> None:
    repository = _repo(tmp_path)
    service = RelationService(repository)

    service.apply_delta("p1", "npc_liuniang", 10)
    service.apply_delta("p2", "npc_liuniang", -10)

    assert repository.get_relation("p1", "npc_liuniang").value == 60
    assert repository.get_relation("p2", "npc_liuniang").value == 40
    assert repository.get_relation("p3", "npc_liuniang").value == 50


def test_unknown_pair_returns_default_relation(tmp_path: Path) -> None:
    repository = _repo(tmp_path)
    relation = repository.get_relation("p_unknown", "npc_unknown")
    assert isinstance(relation, Relation)
    assert relation.value == 50
