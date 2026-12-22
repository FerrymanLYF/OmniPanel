"""事件写入服务：统一登记校验、落库与监听者通知。

用途：
- 所有状态变更服务通过 emit() 写事件，保证类型已登记且 payload 带 tick_seq；
- 监听者（如任务进度）只接收已落库成功后的事件，单监听者异常不影响主流程。
"""

from __future__ import annotations

import logging
from typing import Callable

from app.modules.xiuxian.models.xiuxian import WorldEvent
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.event_registry import ensure_registered, is_public

logger = logging.getLogger("app.xiuxian.event")

EventListener = Callable[[str | None, WorldEvent], None]


class EventService:
    """事件写入与订阅；服务之间不直接互相调用，通过事件解耦。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository
        self._listeners: list[EventListener] = []

    def subscribe(self, listener: EventListener) -> None:
        if listener not in self._listeners:
            self._listeners.append(listener)

    def emit(
        self,
        event_type: str,
        payload: dict,
        player_id: str | None = None,
    ) -> WorldEvent:
        ensure_registered(event_type)
        # 可见范围由注册表决定：private 事件只归属到发起玩家，public 事件全员可见
        scope = "public" if is_public(event_type) else "private"
        event = self.repository.add_event(
            WorldEvent(
                type=event_type,
                payload=payload,
                scope=scope,
                owner_player_id=player_id if scope == "private" else None,
            )
        )
        for listener in list(self._listeners):
            try:
                listener(player_id, event)
            except Exception as error:  # noqa: BLE001 - 监听者故障不得影响主流程
                logger.warning(
                    "stage=event listener_error type=%s error=%s", event_type, error
                )
        return event
