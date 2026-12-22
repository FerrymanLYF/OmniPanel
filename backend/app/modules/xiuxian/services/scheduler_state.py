"""调度状态：用 world_state 键值表持久化节拍序号与启动补偿标记。

用途：
- tick_seq：单调递增的世界节拍序号，写入事件 payload 便于回放与审计；
- startup_compensation_done：启动补偿最多执行一次，重启后不会重复补偿；
- last_tick_at：最近一次 tick 的时间，便于排查调度停滞。
"""

from __future__ import annotations

from datetime import datetime

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository

TICK_SEQ_KEY = "tick_seq"
LAST_TICK_AT_KEY = "last_tick_at"
STARTUP_COMPENSATION_KEY = "startup_compensation_done"


class SchedulerState:
    """世界节拍状态读写；所有值都落 SQLite，不依赖进程内存。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def current_tick(self) -> int:
        raw = self.repository.get_state(TICK_SEQ_KEY)
        if raw is None:
            return 0
        try:
            return int(raw)
        except ValueError:
            return 0

    def next_tick(self) -> int:
        """自增并返回新的 tick_seq。"""
        return self.repository.next_tick_seq()

    def mark_tick_done(self) -> None:
        self.repository.set_state(
            LAST_TICK_AT_KEY, datetime.now().isoformat(timespec="seconds")
        )

    def claim_startup_compensation(self) -> bool:
        """申请启动补偿：仅当从未补偿过时返回 True，并把标记落库。"""
        if self.repository.get_state(STARTUP_COMPENSATION_KEY) == "1":
            return False
        self.repository.set_state(STARTUP_COMPENSATION_KEY, "1")
        return True
