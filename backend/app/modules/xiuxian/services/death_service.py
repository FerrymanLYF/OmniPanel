"""死亡与夺舍池服务：死亡时间、击杀来源与可夺舍候选筛选。

规则（docs/项目整体排期表.md M4-04）：
- 死亡状态、死亡节拍与击杀来源由战斗服务写入 npcs 表，本服务只读筛选；
- 可夺舍池 = 玩家直接击杀 + 死亡节拍距今不超过 pool_days 个世界日；
- 非玩家直接击杀（世界演化/其他 NPC）默认排除，避免凭空捡漏；
- 世界日长度与有效天数来自 content/death.json，调整规则无需改代码。
"""

from __future__ import annotations

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_death


class DeathService:
    """死亡池查询：纯读投影，不修改任何世界状态。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def current_tick(self) -> int:
        raw = self.repository.get_state("tick_seq")
        if raw is None:
            return 0
        try:
            return int(raw)
        except ValueError:
            return 0

    def pool(self, within_days: int | None = None) -> dict:
        """返回可夺舍候选；within_days 可临时收窄窗口，默认取配置值。"""
        config = load_death()
        day_ticks = config["world_day_ticks"]
        days = config["pool_days"] if within_days is None else max(1, within_days)
        window = days * day_ticks
        tick = self.current_tick()

        entries: list[dict] = []
        for npc in self.repository.list_npcs():
            if npc.status != "dead":
                continue
            # V3 剧情：赵屠只能被借刀/苏晚/陷阱等非玩家击杀后夺舍，
            # 玩家亲手击杀的赵屠不进入夺舍池；其他 NPC 仍沿用玩家击杀规则
            if npc.id == "npc_zhaotu":
                if npc.killer_type not in ("npc", "trap", "environment"):
                    continue
            elif npc.killer_type != "player":
                continue
            if window > 0 and tick - npc.died_tick > window:
                continue
            if self.repository.get_active_possession_by_npc(npc.id) is not None:
                continue
            entries.append(
                {
                    "npc_id": npc.id,
                    "name": npc.name,
                    "role": npc.role,
                    "x": npc.x,
                    "y": npc.y,
                    "died_tick": npc.died_tick,
                    "died_day": npc.died_tick // day_ticks,
                    "killer_type": npc.killer_type,
                    "killer_id": npc.killer_id,
                    "age_ticks": max(0, tick - npc.died_tick),
                }
            )

        entries.sort(key=lambda item: (-item["died_tick"], item["npc_id"]))
        return {
            "current_tick": tick,
            "current_day": tick // day_ticks,
            "world_day_ticks": day_ticks,
            "window_days": days,
            "window_ticks": window,
            "npcs": entries,
        }
