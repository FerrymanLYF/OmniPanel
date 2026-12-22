"""网格移动规则：新手村地图边界与阻挡校验（纯规则，不调用 LLM）。

地图尺寸与阻挡格来自 content/map.json，调整地图无需改服务代码；
配置在进程内缓存一次，内容变更后重启生效（与内容外置约定一致）。
"""

from __future__ import annotations

from functools import lru_cache

from app.modules.xiuxian.services.content_loader import load_map


@lru_cache(maxsize=1)
def map_config() -> dict:
    """地图配置缓存；校验失败会抛 ContentConfigError，启动即失败。"""
    return load_map()


def grid_size() -> tuple[int, int]:
    """返回地图宽高（x 上界、y 上界，均为开区间）。"""
    config = map_config()
    return int(config["width"]), int(config["height"])


def blocked_cells() -> frozenset[tuple[int, int]]:
    """返回全部阻挡格坐标。"""
    return frozenset(
        (int(cell["x"]), int(cell["y"])) for cell in map_config()["blocked"]
    )


_VALID_DIRECTIONS = frozenset({(0, 1), (0, -1), (1, 0), (-1, 0)})


class MoveRuleError(ValueError):
    """非法移动方向或步长。"""


def is_in_bounds(x: int, y: int) -> bool:
    width, height = grid_size()
    return 0 <= x < width and 0 <= y < height


def is_blocked(x: int, y: int) -> bool:
    return (x, y) in blocked_cells()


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
    return [list(cell) for cell in sorted(blocked_cells())]


class MoveService:
    """移动领域服务：校验方向与目标，落库更新玩家坐标。纯规则，不调用 LLM。"""

    def __init__(self, repository, events=None) -> None:
        self.repository = repository
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    def move(self, player_id: str, dx: int, dy: int):
        """执行移动，返回 (是否成功, 玩家, 原因)。非法方向抛 MoveRuleError。

        读-改-写必须在一个写事务内完成，否则并发移动会基于旧坐标互相覆盖（丢写）。
        """
        validate_direction(dx, dy)
        player = self.repository.get_player(player_id)
        if player is None:
            return False, None, "玩家不存在"
        if self.repository.get_active_combat(player_id) is not None:
            return False, player, "战斗中无法移动"
        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return False, None, "玩家不存在"
            # 身死是持久状态：不因战斗结束而消失，未复活前不能移动
            if any(item.get("type") == "dead" for item in player.conditions):
                return False, player, "你已身死，无法移动"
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

