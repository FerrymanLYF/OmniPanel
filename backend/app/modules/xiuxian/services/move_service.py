"""网格移动规则：新手村地图边界与阻挡校验（纯规则，不调用 LLM）。

地图为 10×10 网格，坐标 x∈[0,9]、y∈[0,9]，网格外即越界。
阻挡格为新手村内不可踏入的固定位置（丹炉、药田、村口石碑等）。
"""

from __future__ import annotations

GRID_WIDTH = 10
GRID_HEIGHT = 10

BLOCKED_CELLS: frozenset[tuple[int, int]] = frozenset({
    (3, 2),   # 丹炉
    (3, 3),   # 丹炉区
    (5, 5),   # 药田
    (5, 6),   # 药田区
    (7, 1),   # 村口石碑
})

_VALID_DIRECTIONS = frozenset({(0, 1), (0, -1), (1, 0), (-1, 0)})


class MoveRuleError(ValueError):
    """非法移动方向或步长。"""


def is_in_bounds(x: int, y: int) -> bool:
    return 0 <= x < GRID_WIDTH and 0 <= y < GRID_HEIGHT


def is_blocked(x: int, y: int) -> bool:
    return (x, y) in BLOCKED_CELLS


def validate_direction(dx: int, dy: int) -> None:
    if (dx, dy) not in _VALID_DIRECTIONS:
        raise MoveRuleError("仅允许上下左右单步移动")


def can_move(x: int, y: int, dx: int, dy: int) -> tuple[bool, int, int, str]:
    """校验移动，返回 (是否可移动, 目标 x, 目标 y, 原因)。"""
    validate_direction(dx, dy)
    target_x, target_y = x + dx, y + dy
    if not is_in_bounds(target_x, target_y):
        return False, x, y, "越界"
    if is_blocked(target_x, target_y):
        return False, x, y, "被阻挡"
    return True, target_x, target_y, ""


def blocked_cells_grid() -> list[list[int]]:
    """返回阻挡格坐标列表，供前端渲染地图。"""
    return [list(cell) for cell in sorted(BLOCKED_CELLS)]


class MoveService:
    """移动领域服务：校验方向与目标，落库更新玩家坐标。纯规则，不调用 LLM。"""

    def __init__(self, repository, events=None) -> None:
        self.repository = repository
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    def move(self, player_id: str, dx: int, dy: int):
        """执行移动，返回 (是否成功, 玩家, 原因)。非法方向抛 MoveRuleError。"""
        validate_direction(dx, dy)
        player = self.repository.get_player(player_id)
        if player is None:
            return False, None, "玩家不存在"
        can, target_x, target_y, reason = can_move(player.x, player.y, dx, dy)
        if not can:
            return False, player, reason
        origin = (player.x, player.y)
        player.x, player.y = target_x, target_y
        self.repository.save_player(player)
        self.events.emit(
            "player_move",
            {
                "player_id": player_id,
                "from": list(origin),
                "to": [player.x, player.y],
            },
            player_id=player_id,
        )
        return True, player, ""

