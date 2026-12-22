"""数据访问层：通过协议隔离存储，首期实现 JSON 文件仓储。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Protocol

from app.core.config import Settings
from app.modules.panel.models.panel import PanelDefinition, PanelInstance, PanelSnapshot


class PanelRepository(Protocol):
    """仓储协议：后续替换 SQLite / PostgreSQL 时只需实现该协议。"""

    def list_definitions(self) -> list[PanelDefinition]: ...
    def get_definition(self, code: str) -> PanelDefinition | None: ...
    def list_instances(self) -> list[PanelInstance]: ...
    def get_instance(self, instance_id: str) -> PanelInstance | None: ...
    def get_snapshot(self, instance_id: str) -> PanelSnapshot: ...
    def save_instance(self, instance: PanelInstance) -> None: ...
    def save_snapshot(self, snapshot: PanelSnapshot) -> None: ...


class JsonPanelRepository:
    """基于 JSON 文件的实现，UTF-8 编码，写操作加锁。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        settings.data_dir.mkdir(parents=True, exist_ok=True)

    def _read_json(self, path: Path) -> dict:
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_json(self, path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def list_definitions(self) -> list[PanelDefinition]:
        raw = self._read_json(self.settings.definitions_path)
        return [PanelDefinition.model_validate(item) for item in raw.get("definitions", [])]

    def get_definition(self, code: str) -> PanelDefinition | None:
        for definition in self.list_definitions():
            if definition.code == code:
                return definition
        return None

    def list_instances(self) -> list[PanelInstance]:
        raw = self._read_json(self.settings.instances_path)
        return [PanelInstance.model_validate(item) for item in raw.get("instances", [])]

    def get_instance(self, instance_id: str) -> PanelInstance | None:
        for instance in self.list_instances():
            if instance.id == instance_id:
                return instance
        return None

    def get_snapshot(self, instance_id: str) -> PanelSnapshot:
        raw = self._read_json(self.settings.instances_path)
        snapshots = raw.get("snapshots", {})
        if instance_id in snapshots:
            return PanelSnapshot.model_validate(
                {"instance_id": instance_id, **snapshots[instance_id]}
            )
        return PanelSnapshot(instance_id=instance_id)

    def save_instance(self, instance: PanelInstance) -> None:
        with self._lock:
            raw = self._read_json(self.settings.instances_path)
            instances = [
                item
                for item in raw.get("instances", [])
                if item.get("id") != instance.id
            ]
            instances.append(instance.model_dump())
            raw["instances"] = instances
            self._write_json(self.settings.instances_path, raw)

    def save_snapshot(self, snapshot: PanelSnapshot) -> None:
        with self._lock:
            raw = self._read_json(self.settings.instances_path)
            snapshots = raw.setdefault("snapshots", {})
            snapshots[snapshot.instance_id] = {
                "values": snapshot.values,
                "previous_values": snapshot.previous_values,
                "updated_at": snapshot.updated_at,
            }
            self._write_json(self.settings.instances_path, raw)
