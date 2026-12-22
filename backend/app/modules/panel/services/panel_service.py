"""业务逻辑层：定义/实例组装、变化项计算、权限过滤与新场景实例化。"""

from __future__ import annotations

import uuid
from datetime import datetime

from app.modules.panel.dto.panel_dto import (
    BlockViewDTO,
    FieldViewDTO,
    PanelDefinitionDTO,
    PanelInstanceCreateDTO,
    PanelInstanceSummaryDTO,
    PanelViewDTO,
)
from app.modules.panel.models.panel import (
    FieldSpec,
    PanelDefinition,
    PanelInstance,
    PanelSnapshot,
)
from app.modules.panel.repositories.panel_repository import PanelRepository


class PanelDefinitionNotFoundError(Exception):
    """面板定义不存在。"""


class PanelInstanceNotFoundError(Exception):
    """面板实例不存在。"""


class PanelService:
    """所有面板共享同一套业务编排，具体场景差异全部来自定义与实例数据。"""

    def __init__(self, repository: PanelRepository) -> None:
        self.repository = repository

    def list_definitions(self) -> list[PanelDefinitionDTO]:
        result = []
        for definition in self.repository.list_definitions():
            result.append(
                PanelDefinitionDTO(
                    code=definition.code,
                    title=definition.title,
                    icon=definition.icon,
                    category=definition.category,
                    block_types=[block.type for block in definition.blocks],
                    field_count=sum(len(block.fields) for block in definition.blocks),
                    sort_order=definition.sort_order,
                )
            )
        return sorted(result, key=lambda item: (item.sort_order, item.code))

    def list_instances(
        self,
        entity_id: str | None = None,
        definition_code: str | None = None,
    ) -> list[PanelInstanceSummaryDTO]:
        definitions = {
            item.code: item for item in self.repository.list_definitions()
        }
        result = []
        for instance in self.repository.list_instances():
            if entity_id and instance.entity_id != entity_id:
                continue
            if definition_code and instance.definition_code != definition_code:
                continue
            definition = definitions.get(instance.definition_code)
            result.append(
                PanelInstanceSummaryDTO(
                    id=instance.id,
                    definition_code=instance.definition_code,
                    title=instance.title_override
                    or (definition.title if definition else instance.definition_code),
                    entity_id=instance.entity_id,
                    icon=definition.icon if definition else "▣",
                    category=definition.category if definition else "general",
                    sort_order=definition.sort_order if definition else 99,
                )
            )
        return sorted(result, key=lambda item: (item.sort_order, item.id))

    def get_panel(self, instance_id: str, mode: str | None = None) -> PanelViewDTO:
        instance = self.repository.get_instance(instance_id)
        if instance is None:
            raise PanelInstanceNotFoundError(instance_id)
        definition = self.repository.get_definition(instance.definition_code)
        if definition is None:
            raise PanelDefinitionNotFoundError(instance.definition_code)
        snapshot = self.repository.get_snapshot(instance_id)
        return self._assemble(definition, instance, snapshot, mode=mode)

    def create_instance(self, payload: PanelInstanceCreateDTO) -> PanelViewDTO:
        definition = self.repository.get_definition(payload.definition_code)
        if definition is None:
            raise PanelDefinitionNotFoundError(payload.definition_code)

        instance_id = f"{payload.definition_code}-{uuid.uuid4().hex[:8]}"
        instance = PanelInstance(
            id=instance_id,
            definition_code=payload.definition_code,
            entity_id=payload.entity_id,
            title_override=payload.title_override,
            data_binding=payload.data_binding,
            permissions=payload.permissions,
            display_options=payload.display_options,
        )
        snapshot = PanelSnapshot(
            instance_id=instance_id,
            values=payload.values,
            previous_values={},
            updated_at=datetime.now().isoformat(timespec="seconds"),
        )
        self.repository.save_instance(instance)
        self.repository.save_snapshot(snapshot)
        return self.get_panel(instance_id)

    def update_snapshot(self, instance_id: str, values: dict) -> PanelViewDTO:
        if self.repository.get_instance(instance_id) is None:
            raise PanelInstanceNotFoundError(instance_id)
        old = self.repository.get_snapshot(instance_id)
        snapshot = PanelSnapshot(
            instance_id=instance_id,
            values=values,
            previous_values=old.values,
            updated_at=datetime.now().isoformat(timespec="seconds"),
        )
        self.repository.save_snapshot(snapshot)
        return self.get_panel(instance_id)

    def _assemble(
        self,
        definition: PanelDefinition,
        instance: PanelInstance,
        snapshot: PanelSnapshot,
        mode: str | None = None,
    ) -> PanelViewDTO:
        permissions = set(instance.permissions or definition.default_permissions)
        values = snapshot.values
        previous = snapshot.previous_values
        changed_keys = sorted(
            key for key, value in values.items()
            if key in previous and previous[key] != value
        )

        blocks: list[BlockViewDTO] = []
        warnings: list[dict] = []
        for block_spec in definition.blocks:
            if (
                block_spec.visibility != "always"
                and block_spec.visibility not in permissions
                and not (mode == "aggregate" and block_spec.visibility == "aggregate")
            ):
                continue

            fields = [
                self._build_field(field_spec, values, changed_keys, permissions)
                for field_spec in block_spec.fields
            ]

            warning_level = None
            if block_spec.type == "warning_overlay":
                warning_level = str(values.get("severity", "提示"))
                warnings.append(
                    {
                        "level": warning_level,
                        "source": values.get("source", ""),
                        "message": values.get("message", ""),
                    }
                )

            diagnosis = block_spec.diagnosis
            if block_spec.diagnosis_key:
                raw_diagnosis = values.get(block_spec.diagnosis_key)
                if raw_diagnosis is not None:
                    diagnosis = (
                        "；".join(str(part) for part in raw_diagnosis)
                        if isinstance(raw_diagnosis, list)
                        else str(raw_diagnosis)
                    )

            items: list[dict] = []
            if block_spec.type == "list_block":
                items_key = (block_spec.style or {}).get("items_key")
                raw_items = values.get(items_key) if isinstance(items_key, str) else None
                if isinstance(raw_items, list):
                    items = [item for item in raw_items if isinstance(item, dict)]

            blocks.append(
                BlockViewDTO(
                    key=block_spec.key,
                    type=block_spec.type,
                    title=block_spec.title,
                    collapsible=block_spec.collapsible,
                    fields=fields,
                    style=block_spec.style,
                    warning_level=warning_level,
                    diagnosis=diagnosis,
                    items=items,
                )
            )

        return PanelViewDTO(
            instance_id=instance.id,
            definition_code=definition.code,
            title=instance.title_override or definition.title,
            entity_id=instance.entity_id,
            icon=definition.icon,
            category=definition.category,
            blocks=blocks,
            changed_keys=changed_keys,
            warnings=warnings,
            updated_at=snapshot.updated_at,
        )

    @staticmethod
    def _build_field(
        spec: FieldSpec,
        values: dict,
        changed_keys: list[str],
        permissions: set[str],
    ) -> FieldViewDTO:
        locked = bool(
            spec.required_permission
            and spec.required_permission not in permissions
        )
        if locked:
            return FieldViewDTO(
                key=spec.key,
                label=spec.label,
                value=None,
                display="信息被屏蔽" if spec.hidden_when_locked else "???",
                unit=spec.unit,
                color=None,
                changed=False,
                highlight_change=spec.highlight_change,
                locked=True,
            )

        raw = values.get(spec.key, spec.default)
        note = spec.note
        if spec.note_key:
            raw_note = values.get(spec.note_key)
            if raw_note is not None:
                note = str(raw_note)
        return FieldViewDTO(
            key=spec.key,
            label=spec.label,
            value=raw,
            display=PanelService._format_value(raw, spec),
            unit=spec.unit,
            color=PanelService._threshold_color(raw, spec),
            changed=spec.key in changed_keys,
            highlight_change=spec.highlight_change,
            locked=False,
            note=note,
            tag=spec.tag,
            status=spec.status,
            description=spec.description,
        )

    @staticmethod
    def _format_value(raw: object, spec: FieldSpec) -> str:
        if raw is None:
            return ""
        if isinstance(raw, list):
            text = "、".join(str(item) for item in raw)
        else:
            text = str(raw)
        return f"{text}{spec.unit}" if spec.unit and text else text

    @staticmethod
    def _threshold_color(raw: object, spec: FieldSpec) -> str | None:
        if not spec.thresholds:
            return None
        key = str(raw)
        return spec.thresholds.get(key) or spec.thresholds.get("*")
