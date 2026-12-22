"""修仙模块表现层：仅编排本模块服务，通过 FastAPI 路由对外暴露数据。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.container import get_npc_service
from app.modules.xiuxian.dto.xiuxian_dto import NpcSummaryDTO, XiuxianModuleStatusDTO
from app.modules.xiuxian.services.npc_service import NpcService

router = APIRouter(prefix="/api/xiuxian", tags=["Xiuxian"])


@router.get(
    "/health",
    response_model=XiuxianModuleStatusDTO,
    summary="修仙模块地基状态",
)
def xiuxian_health(
    service: NpcService = Depends(get_npc_service),
) -> XiuxianModuleStatusDTO:
    npcs = service.list_npcs()
    return XiuxianModuleStatusDTO(
        capabilities=["sqlite-state", "npc-program-layer", "llm-narrator-stub"],
        npc_count=len(npcs),
    )


@router.get(
    "/npcs",
    response_model=list[NpcSummaryDTO],
    summary="获取新手村 NPC 列表",
)
def list_npcs(
    service: NpcService = Depends(get_npc_service),
) -> list[NpcSummaryDTO]:
    return [NpcSummaryDTO.from_model(npc) for npc in service.list_npcs()]
