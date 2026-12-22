"""修仙模块数据传输对象：Controller 与前端之间的契约。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.modules.xiuxian.models.xiuxian import Npc


class XiuxianModuleStatusDTO(BaseModel):
    module: str = "xiuxian"
    status: str = "foundation"
    capabilities: list[str] = Field(default_factory=list)
    npc_count: int = 0


class NpcSummaryDTO(BaseModel):
    id: str
    name: str
    role: str
    x: int
    y: int
    current_goal: str

    @classmethod
    def from_model(cls, npc: Npc) -> "NpcSummaryDTO":
        return cls(
            id=npc.id,
            name=npc.name,
            role=npc.role,
            x=npc.x,
            y=npc.y,
            current_goal=npc.current_goal,
        )
