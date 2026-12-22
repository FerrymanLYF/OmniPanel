"""通用面板核心能力测试：分层组装、变化项、权限屏蔽与零代码扩展。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import BACKEND_ROOT, Settings
from app.core.container import get_panel_service
from app.main import app
from app.modules.panel.dto.panel_dto import PanelInstanceCreateDTO
from app.modules.panel.repositories.panel_repository import JsonPanelRepository
from app.modules.panel.services.panel_service import (
    PanelDefinitionNotFoundError,
    PanelInstanceNotFoundError,
    PanelService,
)


@pytest.fixture()
def isolated_service(tmp_path: Path) -> PanelService:
    """使用临时数据副本，避免测试污染真实示例数据。"""
    for name in ("panel_definitions.json", "panel_instances.json"):
        shutil.copy(BACKEND_ROOT / "data" / name, tmp_path / name)
    return PanelService(JsonPanelRepository(Settings(data_dir=tmp_path)))


def test_definitions_and_instances_cover_priority_six(isolated_service: PanelService) -> None:
    definitions = isolated_service.list_definitions()
    assert [item.code for item in definitions] == [
        "character_status",
        "system_info",
        "quest",
        "skill_item",
        "warning",
        "log",
    ]
    instances = isolated_service.list_instances()
    assert len(instances) == 6
    for instance in instances:
        view = isolated_service.get_panel(instance.id)
        assert view.definition_code == instance.definition_code
        assert view.blocks
        assert all(block.type in {
            "entity_card", "status_block", "info_block", "timeline", "warning_overlay"
        } for block in view.blocks)


def test_changed_keys_and_permission_masking(isolated_service: PanelService) -> None:
    view = isolated_service.get_panel("character_status-linyue")
    assert "hp" in view.changed_keys
    assert "statuses" in view.changed_keys
    hp_field = next(
        field
        for block in view.blocks
        for field in block.fields
        if field.key == "hp"
    )
    assert hp_field.changed is True

    locked_view = isolated_service.get_panel("skill_item-fireball")
    hidden_field = next(
        field
        for block in locked_view.blocks
        for field in block.fields
        if field.key == "hidden_property"
    )
    assert hidden_field.locked is True
    assert hidden_field.display == "信息被屏蔽"

    # 提升权限后同一实例可查看隐藏属性，无需改任何代码
    repository = isolated_service.repository
    instance = repository.get_instance("skill_item-fireball")
    assert instance is not None
    instance.permissions = ["user", "admin"]
    repository.save_instance(instance)
    unlocked = isolated_service.get_panel("skill_item-fireball")
    visible_field = next(
        field
        for block in unlocked.blocks
        for field in block.fields
        if field.key == "hidden_property"
    )
    assert visible_field.locked is False
    assert "冰系" in visible_field.display


def test_new_scene_by_definition_and_instance_only(isolated_service: PanelService) -> None:
    """验证核心诉求：新增场景只加定义与实例，不改后端代码。"""
    definitions_path = isolated_service.repository.settings.definitions_path
    payload = json.loads(definitions_path.read_text(encoding="utf-8"))
    payload["definitions"].append(
        {
            "code": "relationship",
            "title": "好感度/关系面板",
            "icon": "💬",
            "category": "social",
            "sort_order": 7,
            "default_permissions": ["user"],
            "blocks": [
                {
                    "key": "person",
                    "type": "entity_card",
                    "title": "人物卡",
                    "fields": [
                        {"key": "name", "label": "姓名"},
                        {"key": "identity", "label": "身份"}
                    ]
                },
                {
                    "key": "bond",
                    "type": "status_block",
                    "title": "关系数值",
                    "fields": [
                        {"key": "affinity", "label": "好感度", "highlight_change": True},
                        {"key": "tag", "label": "关系标签"}
                    ]
                },
                {
                    "key": "events",
                    "type": "timeline",
                    "title": "关键记忆",
                    "fields": [{"key": "events", "label": "事件", "value_type": "list"}]
                }
            ]
        }
    )
    definitions_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    created = isolated_service.create_instance(
        PanelInstanceCreateDTO(
            definition_code="relationship",
            entity_id="npc-01",
            values={
                "name": "苏岚",
                "identity": "北境斥候",
                "affinity": 35,
                "tag": "友善",
                "events": ["共同击退廊道异兽"]
            },
        )
    )
    assert created.definition_code == "relationship"
    assert [block.type for block in created.blocks] == [
        "entity_card", "status_block", "timeline"
    ]

    updated = isolated_service.update_snapshot(
        created.instance_id,
        {
            "name": "苏岚",
            "identity": "北境斥候",
            "affinity": 50,
            "tag": "信任",
            "events": ["共同击退廊道异兽", "赠送疗伤草药"]
        },
    )
    assert "affinity" in updated.changed_keys


def test_not_found_errors(isolated_service: PanelService) -> None:
    with pytest.raises(PanelInstanceNotFoundError):
        isolated_service.get_panel("missing-id")
    with pytest.raises(PanelDefinitionNotFoundError):
        isolated_service.create_instance(
            PanelInstanceCreateDTO(definition_code="missing", entity_id="test")
        )


def test_api_contract_and_swagger(tmp_path: Path) -> None:
    for name in ("panel_definitions.json", "panel_instances.json"):
        shutil.copy(BACKEND_ROOT / "data" / name, tmp_path / name)
    service = PanelService(JsonPanelRepository(Settings(data_dir=tmp_path)))
    app.dependency_overrides[get_panel_service] = lambda: service
    try:
        client = TestClient(app)
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200
        assert client.get("/api/health").json() == {"status": "ok"}

        definitions = client.get("/api/panel-definitions").json()
        assert len(definitions) == 6

        panels = client.get("/api/panels").json()
        assert len(panels) == 6

        view = client.get("/api/panels/character_status-linyue").json()
        assert view["title"] == "角色状态面板"
        assert "hp" in view["changed_keys"]
        assert "note" in view["blocks"][1]["fields"][0]

        legacy_quest = client.get("/api/panels/quest-main-01").json()
        assert all(block["key"] != "quest_list" for block in legacy_quest["blocks"])
        aggregate_quest = client.get("/api/panels/quest-main-01?mode=aggregate").json()
        assert any(block["key"] == "quest_list" and len(block["items"]) == 3 for block in aggregate_quest["blocks"])

        created = client.post(
            "/api/panel-instances",
            json={
                "definition_code": "system_info",
                "entity_id": "system-2",
                "values": {"system_name": "测试系统", "version": "v0.1"}
            },
        )
        assert created.status_code == 201
        assert created.json()["definition_code"] == "system_info"

        updated = client.put(
            "/api/panels/character_status-linyue/snapshot",
            json={"values": {"hp": 95, "mp": 45}},
        )
        assert updated.status_code == 200
        assert "hp" in updated.json()["changed_keys"]

        assert client.get("/api/panels/not-exist").status_code == 404
        bad = client.post(
            "/api/panel-instances",
            json={"definition_code": "unknown", "entity_id": "x"},
        )
        assert bad.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_aggregate_metadata_and_legacy_compatibility(isolated_service: PanelService) -> None:
    """聚合视图增量字段透传，且旧视图契约与变化项不受影响。"""
    char_view = isolated_service.get_panel("character_status-linyue")
    strength = next(
        field
        for block in char_view.blocks
        for field in block.fields
        if field.key == "strength"
    )
    assert strength.note == "比昨天高 2"
    effects = next(block for block in char_view.blocks if block.key == "effects")
    assert effects.diagnosis and "3 天" in effects.diagnosis
    assert "hp" in char_view.changed_keys and "statuses" in char_view.changed_keys
    assert all(block.items == [] for block in char_view.blocks)

    legacy_quest = isolated_service.get_panel("quest-main-01")
    assert all(block.key != "quest_list" for block in legacy_quest.blocks)
    aggregate_quest = isolated_service.get_panel("quest-main-01", mode="aggregate")
    quest_list = next(block for block in aggregate_quest.blocks if block.key == "quest_list")
    assert quest_list.type == "list_block"
    assert len(quest_list.items) == 3
    assert quest_list.items[2]["status"] == "锁定"
    assert "progress" in aggregate_quest.changed_keys
    assert "quest_items" not in aggregate_quest.changed_keys
