"""数据传输对象：Controller 与 Service、前端之间的契约。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.modules.panel.models.panel import BlockType


class FieldViewDTO(BaseModel):
    key: str
    label: str
    value: Any = None
    display: str = ""
    unit: str | None = None
    color: str | None = None
    changed: bool = False
    highlight_change: bool = False
    locked: bool = False
    note: str | None = None
    tag: str | None = None
    status: str | None = None
    description: str | None = None


class BlockViewDTO(BaseModel):
    key: str
    type: BlockType
    title: str
    collapsible: bool = True
    fields: list[FieldViewDTO] = Field(default_factory=list)
    style: dict[str, Any] = Field(default_factory=dict)
    warning_level: str | None = None
    diagnosis: str | None = None
    items: list[dict[str, Any]] = Field(default_factory=list)


class PanelViewDTO(BaseModel):
    instance_id: str
    definition_code: str
    title: str
    entity_id: str
    icon: str = "▣"
    category: str = "general"
    blocks: list[BlockViewDTO] = Field(default_factory=list)
    changed_keys: list[str] = Field(default_factory=list)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: str = ""


class PanelDefinitionDTO(BaseModel):
    code: str
    title: str
    icon: str = "▣"
    category: str = "general"
    block_types: list[BlockType] = Field(default_factory=list)
    field_count: int = 0
    sort_order: int = 0


class PanelInstanceSummaryDTO(BaseModel):
    id: str
    definition_code: str
    title: str
    entity_id: str
    icon: str = "▣"
    category: str = "general"
    sort_order: int = 0


class PanelInstanceCreateDTO(BaseModel):
    definition_code: str
    entity_id: str
    title_override: str | None = None
    data_binding: str = "snapshot"
    permissions: list[str] = Field(default_factory=list)
    display_options: dict[str, Any] = Field(default_factory=dict)
    values: dict[str, Any] = Field(default_factory=dict)


class SnapshotUpdateDTO(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
