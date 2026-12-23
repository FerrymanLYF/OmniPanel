"""世界节拍服务：NPC 按 current_goal 活动并生成 world_events。

设计要点：
- 单次 tick 为纯确定性规则，可在测试中直接调用，不等待真实 30 秒；
- 每次 tick 先从 world_state 取单调递增 tick_seq，写入全部事件 payload；
- NPC 优先按目标方向移动一步，受阻则尝试反向，均不可行则原地停留；
- 单个 NPC 的异常被隔离，不影响其他 NPC 与接口可用性，并记 stage=tick 结构化日志。
"""

from __future__ import annotations

import logging

from app.modules.xiuxian.models.xiuxian import WorldEvent
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.move_service import can_move
from app.modules.xiuxian.services.scheduler_state import SchedulerState

logger = logging.getLogger("app.xiuxian.tick")

GOAL_DIRECTION_RULES: tuple[tuple[tuple[str, ...], tuple[int, int]], ...] = (
    (("巡逻",), (0, 1)),
    (("丹炉", "开炉"), (0, -1)),
    (("药田", "采药", "收成"), (1, 0)),
)

DEFAULT_DIRECTION = (0, 1)
PRUNE_EVERY_TICKS = 100


def direction_for_goal(goal: str) -> tuple[int, int]:
    """按 NPC 当前目标推导移动方向偏好。"""
    text = goal or ""
    for keywords, direction in GOAL_DIRECTION_RULES:
        if any(keyword in text for keyword in keywords):
            return direction
    return DEFAULT_DIRECTION


class TickService:
    """世界节拍领域服务：驱动 NPC 活动并把变化写入事件表。"""

    def __init__(
        self,
        repository: XiuxianRepository,
        retention_days: int = 7,
        retention_max: int = 5000,
        worry_service=None,
    ) -> None:
        self.repository = repository
        self.scheduler_state = SchedulerState(repository)
        self.retention_days = retention_days
        self.retention_max = retention_max
        self.worry_service = worry_service

    def run_tick(self) -> list[WorldEvent]:
        """执行一次世界节拍；返回成功产生的事件（单 NPC 失败的跳过并记录日志）。"""
        tick_seq = self.scheduler_state.next_tick()
        events: list[WorldEvent] = []
        for npc in self.repository.list_npcs():
            if not npc.is_alive:
                continue
            try:
                events.append(self._tick_one(npc, tick_seq))
            except Exception as error:  # noqa: BLE001 - 单 NPC 故障不得中断整轮节拍
                logger.warning(
                    "stage=tick tick_seq=%s npc_id=%s error=%s",
                    tick_seq,
                    npc.id,
                    error,
                    exc_info=True,
                )
        if self.worry_service is not None:
            try:
                self.worry_service.advance_tick(tick_seq)
            except Exception as error:  # noqa: BLE001 - 挂念推进失败不中断节拍
                logger.warning(
                    "stage=worry tick_seq=%s error=%s", tick_seq, error
                )
        if tick_seq % PRUNE_EVERY_TICKS == 0:
            self.prune_events()
        self.scheduler_state.mark_tick_done()
        logger.info(
            "stage=tick tick_seq=%s event_count=%s",
            tick_seq,
            len(events),
        )
        return events

    def prune_events(self) -> int:
        """按保留策略清理历史事件；有删除时写一条审计事件。"""
        removed = self.repository.prune_events(
            keep_days=self.retention_days, keep_max=self.retention_max
        )
        if removed:
            self.repository.add_event(
                WorldEvent(
                    type="events_pruned",
                    payload={
                        "removed": removed,
                        "keep_days": self.retention_days,
                        "keep_max": self.retention_max,
                    },
                )
            )
        return removed

    def _tick_one(self, npc, tick_seq: int) -> WorldEvent:
        dx, dy = direction_for_goal(npc.current_goal)
        moved = self._try_step(npc, dx, dy) or self._try_step(npc, -dx, -dy)
        if moved:
            self.repository.save_npc(npc)
        return self.repository.add_event(
            WorldEvent(
                type="npc_move" if moved else "npc_idle",
                payload={
                    "npc_id": npc.id,
                    "name": npc.name,
                    "x": npc.x,
                    "y": npc.y,
                    "current_goal": npc.current_goal,
                    "moved": moved,
                    "tick_seq": tick_seq,
                },
            )
        )

    @staticmethod
    def _try_step(npc, dx: int, dy: int) -> bool:
        """尝试让 NPC 走一步；成功则就地更新坐标并返回 True。"""
        can, target_x, target_y, _reason = can_move(npc.x, npc.y, dx, dy)
        if not can:
            return False
        npc.x, npc.y = target_x, target_y
        return True

    def list_events(self, since: int = 0) -> list[WorldEvent]:
        """按事件 id 游标读取新增事件，供前端增量轮询。"""
        return self.repository.list_events(since=since)
