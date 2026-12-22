"""世界节拍服务：NPC 按 current_goal 活动并生成 world_events。

设计要点：
- 单次 tick 为纯确定性规则，可在测试中直接调用，不等待真实 30 秒；
- NPC 优先按目标方向移动一步，受阻则尝试反向，均不可行则原地停留；
- 每个 NPC 每次 tick 产出一条事件（npc_move / npc_idle），便于前端增量轮询。
"""

from __future__ import annotations

from app.modules.xiuxian.models.xiuxian import WorldEvent
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.move_service import can_move

GOAL_DIRECTION_RULES: tuple[tuple[tuple[str, ...], tuple[int, int]], ...] = (
    (("巡逻",), (0, 1)),
    (("丹炉", "开炉"), (0, -1)),
    (("药田", "采药", "收成"), (1, 0)),
)

DEFAULT_DIRECTION = (0, 1)


def direction_for_goal(goal: str) -> tuple[int, int]:
    """按 NPC 当前目标推导移动方向偏好。"""
    text = goal or ""
    for keywords, direction in GOAL_DIRECTION_RULES:
        if any(keyword in text for keyword in keywords):
            return direction
    return DEFAULT_DIRECTION


class TickService:
    """世界节拍领域服务：驱动 NPC 活动并把变化写入事件表。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def run_tick(self) -> list[WorldEvent]:
        """执行一次世界节拍，返回本次产生的事件列表。"""
        events: list[WorldEvent] = []
        for npc in self.repository.list_npcs():
            dx, dy = direction_for_goal(npc.current_goal)
            moved = self._try_step(npc, dx, dy) or self._try_step(npc, -dx, -dy)

            if moved:
                self.repository.save_npc(npc)

            events.append(
                self.repository.add_event(
                    WorldEvent(
                        type="npc_move" if moved else "npc_idle",
                        payload={
                            "npc_id": npc.id,
                            "name": npc.name,
                            "x": npc.x,
                            "y": npc.y,
                            "current_goal": npc.current_goal,
                            "moved": moved,
                        },
                    )
                )
            )
        return events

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
