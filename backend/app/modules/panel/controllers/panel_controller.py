"""表现层：只处理 HTTP 请求/响应，业务逻辑全部委托给 PanelService。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.container import get_panel_service
from app.modules.panel.dto.panel_dto import (
    PanelDefinitionDTO,
    PanelInstanceCreateDTO,
    PanelInstanceSummaryDTO,
    PanelViewDTO,
    SnapshotUpdateDTO,
)
from app.modules.panel.services.panel_service import (
    PanelDefinitionNotFoundError,
    PanelInstanceNotFoundError,
    PanelService,
)

router = APIRouter(prefix="/api", tags=["OmniPanel"])


@router.get("/health", summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get(
    "/panel-definitions",
    response_model=list[PanelDefinitionDTO],
    summary="获取面板定义目录",
)
def list_panel_definitions(
    service: PanelService = Depends(get_panel_service),
) -> list[PanelDefinitionDTO]:
    return service.list_definitions()


@router.get(
    "/panels",
    response_model=list[PanelInstanceSummaryDTO],
    summary="获取面板实例列表",
)
def list_panels(
    entity_id: str | None = None,
    definition_code: str | None = None,
    service: PanelService = Depends(get_panel_service),
) -> list[PanelInstanceSummaryDTO]:
    return service.list_instances(entity_id=entity_id, definition_code=definition_code)


@router.get(
    "/panels/{instance_id}",
    response_model=PanelViewDTO,
    summary="获取组装后的面板视图",
    responses={404: {"description": "面板实例或定义不存在"}},
)
def get_panel(
    instance_id: str,
    mode: str | None = None,
    service: PanelService = Depends(get_panel_service),
) -> PanelViewDTO:
    try:
        return service.get_panel(instance_id, mode=mode)
    except PanelInstanceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"面板实例不存在：{instance_id}",
        ) from exc
    except PanelDefinitionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"面板定义不存在：{exc}",
        ) from exc


@router.post(
    "/panel-instances",
    response_model=PanelViewDTO,
    status_code=status.HTTP_201_CREATED,
    summary="实例化一个新面板（无需新增代码）",
    responses={400: {"description": "面板定义不存在"}},
)
def create_panel_instance(
    payload: PanelInstanceCreateDTO,
    service: PanelService = Depends(get_panel_service),
) -> PanelViewDTO:
    try:
        return service.create_instance(payload)
    except PanelDefinitionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"未注册的面板定义：{exc}",
        ) from exc


@router.put(
    "/panels/{instance_id}/snapshot",
    response_model=PanelViewDTO,
    summary="更新状态快照并计算变化项",
    responses={404: {"description": "面板实例不存在"}},
)
def update_panel_snapshot(
    instance_id: str,
    payload: SnapshotUpdateDTO,
    service: PanelService = Depends(get_panel_service),
) -> PanelViewDTO:
    try:
        return service.update_snapshot(instance_id, payload.values)
    except PanelInstanceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"面板实例不存在：{instance_id}",
        ) from exc
