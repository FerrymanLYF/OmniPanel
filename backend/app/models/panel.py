"""领域模型：面板定义、实例与状态快照。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

BlockType = Literal[
    "entity_card",
    "status_block",
    "info_block",
    "timeline",
    "warning_overlay",
    "list_block",
]


class FieldSpec(BaseModel):
    """字段元数据：展示规则与权限约束全部由配置驱动。"""

    key: str
    label: str
    value_type: str = "text"
    unit: str | None = None
    format: str | None = None
    thresholds: dict[str, str] = Field(default_factory=dict)
    highlight_change: bool = False
    hidden_when_locked: bool = False
    required_permission: str | None = None
    default: Any = None
    note: str | None = None
    note_key: str | None = None
    tag: str | None = None
    status: str | None = None
    description: str | None = None


class BlockSpec(BaseModel):
    """块定义：对应前端通用组件之一。"""

    key: str
    type: BlockType
    title: str
    collapsible: bool = True
    fields: list[FieldSpec] = Field(default_factory=list)
    style: dict[str, Any] = Field(default_factory=dict)
    visibility: str = "always"
    diagnosis: str | None = None
    diagnosis_key: str | None = None


class PanelDefinition(BaseModel):
    """定义对象：描述一类面板长什么样。"""

    code: str
    title: str
    icon: str = "▣"
    category: str = "general"
    blocks: list[BlockSpec] = Field(default_factory=list)
    default_permissions: list[str] = Field(default_factory=list)
    sort_order: int = 0


class PanelInstance(BaseModel):
    """实例化对象：把定义绑定到具体实体与数据源。"""

    id: str
    definition_code: str
    entity_id: str
    title_override: str | None = None
    data_binding: str = "snapshot"
    permissions: list[str] = Field(default_factory=list)
    display_options: dict[str, Any] = Field(default_factory=dict)


class PanelSnapshot(BaseModel):
    """状态快照：当前值与上一次值用于计算变化项。"""

    instance_id: str
    values: dict[str, Any] = Field(default_factory=dict)
    previous_values: dict[str, Any] = Field(default_factory=dict)
    updated_at: str = ""
