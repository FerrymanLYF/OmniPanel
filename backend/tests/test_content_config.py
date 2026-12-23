"""M3-07 内容配置外置测试：加载校验、引用完整性、启动即失败与地图驱动规则。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services import content_loader, move_service
from app.modules.xiuxian.services.content_loader import (
    ContentConfigError,
    load_items,
    load_npcs,
    load_player,
    load_quests,
    validate_content,
)
from app.modules.xiuxian.services.npc_service import NpcService

MINIMAL_MAP = {
    "width": 10,
    "height": 10,
    "blocked": [{"x": 3, "y": 2, "label": "丹炉"}],
}
MINIMAL_NPCS = [
    {
        "id": "npc_qinghe",
        "name": "青禾",
        "role": "丹房学徒",
        "x": 4,
        "y": 3,
        "current_goal": "守着丹炉等开炉",
        "personality": "话少",
    }
]
MINIMAL_ITEMS = [
    {
        "id": "item_heal_pill",
        "name": "回气丹",
        "kind": "consumable",
        "description": "",
        "stackable": True,
        "effect": {"type": "heal", "value": 30},
    }
]
MINIMAL_REALMS = [
    {"id": "realm_qi_1", "name": "炼气一层", "order": 1, "cultivation_required": 0}
]


def _write(directory: Path, file_name: str, payload) -> None:
    (directory / file_name).write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


@pytest.fixture()
def content_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "content"
    directory.mkdir()
    monkeypatch.setattr(content_loader, "CONTENT_DIR", directory)
    return directory


@pytest.fixture(autouse=True)
def _clear_map_cache():
    move_service.map_config.cache_clear()
    yield
    move_service.map_config.cache_clear()


def test_validate_content_reports_all_configs() -> None:
    summary = validate_content()

    assert summary == {
        "items": 7,
        "shops": 0,
        "quests": 0,
        "npcs": 5,
        "realms": 12,
        "blocked_cells": 5,
        "cultivation_config": 1,
        "death_config": 1,
        "possession_config": 1,
        "story_config": 1,
    }


def test_seeds_come_from_content(tmp_path: Path) -> None:
    repository = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repository).ensure_seed()

    npc_ids = [npc.id for npc in repository.list_npcs()]
    assert npc_ids == [
        "npc_shibo",
        "npc_suwan",
        "npc_zhaoda",
        "npc_zhaoer",
        "npc_zhaotu",
    ]
    player = repository.get_player("player_default")
    assert player is not None
    assert (player.name, player.x, player.y, player.realm) == (
        "陈平",
        1,
        1,
        "炼气一层",
    )


def test_map_config_drives_move_rules(content_dir: Path) -> None:
    _write(
        content_dir,
        "map.json",
        {"width": 12, "height": 12, "blocked": [{"x": 0, "y": 5, "label": "石墙"}]},
    )

    assert move_service.grid_size() == (12, 12)
    assert move_service.is_in_bounds(11, 11) is True
    assert move_service.is_blocked(0, 5) is True
    assert move_service.blocked_cells_grid() == [[0, 5]]
    ok, target_x, target_y, _ = move_service.can_move(11, 11, 1, 0)
    assert (ok, target_x, target_y) == (False, 11, 11)


def test_missing_content_file_fails_fast(content_dir: Path) -> None:
    with pytest.raises(ContentConfigError) as error:
        validate_content()

    assert "缺少内容配置" in str(error.value)


def test_invalid_json_reports_line(content_dir: Path) -> None:
    (content_dir / "items.json").write_text("[{", encoding="utf-8")

    with pytest.raises(ContentConfigError) as error:
        load_items()

    assert "JSON 解析失败" in str(error.value)


def test_npc_on_blocked_cell_is_rejected(content_dir: Path) -> None:
    _write(content_dir, "map.json", MINIMAL_MAP)
    blocked_npc = dict(MINIMAL_NPCS[0], x=3, y=2)
    _write(content_dir, "npcs.json", [blocked_npc])

    with pytest.raises(ContentConfigError) as error:
        load_npcs()

    assert "阻挡格" in str(error.value)


def test_quest_unknown_npc_is_rejected(content_dir: Path) -> None:
    _write(content_dir, "map.json", MINIMAL_MAP)
    _write(content_dir, "npcs.json", MINIMAL_NPCS)
    _write(content_dir, "items.json", MINIMAL_ITEMS)
    _write(
        content_dir,
        "quests.json",
        [
            {
                "id": "quest_orphan",
                "name": "孤儿任务",
                "giver_npc_id": "npc_unknown",
                "objective": {"event_type": "talk", "count": 1},
                "rewards": {"spirit_stones": 1},
            }
        ],
    )

    with pytest.raises(ContentConfigError) as error:
        load_quests()

    assert "发布 NPC 不存在" in str(error.value)


def test_quest_unknown_event_type_is_rejected(content_dir: Path) -> None:
    _write(content_dir, "map.json", MINIMAL_MAP)
    _write(content_dir, "npcs.json", MINIMAL_NPCS)
    _write(content_dir, "items.json", MINIMAL_ITEMS)
    _write(
        content_dir,
        "quests.json",
        [
            {
                "id": "quest_bad_event",
                "name": "非法事件任务",
                "giver_npc_id": "npc_qinghe",
                "objective": {"event_type": "teleport", "count": 1},
                "rewards": {"spirit_stones": 1},
            }
        ],
    )

    with pytest.raises(ContentConfigError) as error:
        load_quests()

    assert "未登记事件" in str(error.value)


def test_player_realm_must_exist(content_dir: Path) -> None:
    _write(content_dir, "map.json", MINIMAL_MAP)
    _write(content_dir, "realms.json", MINIMAL_REALMS)
    _write(
        content_dir,
        "player.json",
        {"id": "player_default", "name": "林越", "x": 1, "y": 1, "realm": "元婴期"},
    )

    with pytest.raises(ContentConfigError) as error:
        load_player()

    assert "境界未在 realms.json 定义" in str(error.value)


def test_startup_fails_when_content_broken(content_dir: Path) -> None:
    """应用启动时校验内容配置：缺文件直接启动失败，不进入半可用状态。"""
    from fastapi.testclient import TestClient

    from app.main import app

    with pytest.raises(ContentConfigError):
        with TestClient(app):
            pass
