"""V3 任务内容与旧任务清理回归：任务板留空，服务不崩溃且接口契约稳定。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.container import get_quest_service
from app.main import app
from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.content_loader import load_quests
from app.modules.xiuxian.services.event_service import EventService
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.npc_service import NpcService
from app.modules.xiuxian.services.quest_service import QuestError, QuestService


@pytest.fixture()
def repository(tmp_path: Path) -> SqliteXiuxianRepository:
    repo = SqliteXiuxianRepository(tmp_path / "world.db")
    NpcService(repo).ensure_seed()
    return repo


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _service(repo: SqliteXiuxianRepository) -> QuestService:
    events = EventService(repo)
    inventory = InventoryService(repo, events)
    inventory.sync_content()
    service = QuestService(repo, inventory, events)
    service.sync_content()
    return service


def test_v3_quest_content_is_empty(repository: SqliteXiuxianRepository) -> None:
    assert load_quests() == []
    service = _service(repository)
    assert repository.list_quests() == []

    view = service.view("player_default")
    assert view == {"player_id": "player_default", "quests": []}
    assert service.view("ghost") is None
    assert service.entries("player_default") == []
    with pytest.raises(QuestError):
        service.accept("player_default", "quest_greet_qinghe")


def test_quest_api_contract(repository: SqliteXiuxianRepository) -> None:
    service = _service(repository)
    app.dependency_overrides[get_quest_service] = lambda: service
    client = TestClient(app)

    response = client.get("/api/quests/player_default")
    assert response.status_code == 200
    assert response.json() == {"player_id": "player_default", "quests": []}
    assert client.get("/api/quests/ghost").status_code == 404
    assert (
        client.post(
            "/api/quests/accept",
            json={"player_id": "player_default", "quest_id": "quest_greet_qinghe"},
        ).status_code
        == 400
    )
