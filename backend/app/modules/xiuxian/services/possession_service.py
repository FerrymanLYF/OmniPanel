"""魂穿服务：原生 → 接管 → 代管 → 残魂 的简化状态机。

规则（docs/项目整体排期表.md M4-05）：
- 只能接管「玩家击杀且在死亡池有效期内」的躯体，池内规则由 DeathService 统一裁决；
- 先到先得：同一躯体同一时刻只允许一个玩家接管，配短锁（lock_ticks）防并发抢占；
- 状态机：native → takeover → proxy → remnant，remnant 为终态不可回归，非法转换抛 PossessionError；
- 旧识怀疑检定只做占位：按阈值掷点并记录 seed/roll，不阻断接管，供后续叙事使用。
"""

from __future__ import annotations

import random
from datetime import datetime

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_possession
from app.modules.xiuxian.services.death_service import DeathService

STATE_NATIVE = "native"
STATE_TAKEOVER = "takeover"
STATE_PROXY = "proxy"
STATE_REMNANT = "remnant"

ADVANCE_MAP = {STATE_TAKEOVER: STATE_PROXY, STATE_PROXY: STATE_REMNANT}


class PossessionError(ValueError):
    """魂穿规则违规（躯体不可接管、重复接管、非法状态转换等）。"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class PossessionService:
    """魂穿领域服务：状态与锁定全部落库，前端只读投影。"""

    def __init__(self, repository: XiuxianRepository, events=None) -> None:
        self.repository = repository
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    # ------------------------------------------------------------------ 查询
    def view(self, player_id: str) -> dict | None:
        """魂穿视图：当前状态 + 当前躯体 + 最近历史；玩家不存在返回 None。"""
        player = self.repository.get_player(player_id)
        if player is None:
            return None
        active = self.repository.get_active_possession(player_id)
        history = [
            self._entry(record)
            for record in self.repository.list_possession_history(player_id, limit=5)
            if record["ended_tick"] > 0
        ]
        return {
            "player_id": player_id,
            "state": active["state"] if active else STATE_NATIVE,
            "possession": self._entry(active) if active else None,
            "history": history,
        }

    # ------------------------------------------------------------------ 状态机
    def enter(self, player_id: str, npc_id: str, seed: int | None = None) -> dict | None:
        """接管一具死亡躯体；玩家不存在返回 None，规则违规抛 PossessionError。"""
        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return None
            if self.repository.get_active_possession(player_id) is not None:
                raise PossessionError("你已在接管他人躯体，需先回归原生")

            pool = {
                entry["npc_id"]
                for entry in DeathService(self.repository).pool()["npcs"]
            }
            if npc_id not in pool:
                raise PossessionError("该躯体不在可夺舍池内（需玩家击杀且在有效期内）")

            tick = self._current_tick()
            locking = self.repository.get_locking_possession(npc_id, tick)
            if locking is not None and locking["player_id"] != player_id:
                raise PossessionError("该躯体正被他人锁定，请稍后再试")

            config = load_possession()
            threshold = min(
                100,
                config["suspicion_base_threshold"]
                + player.stats.get("luk", 0) // config["suspicion_luck_divisor"],
            )
            if seed is None:
                seed = random.SystemRandom().randint(1, 2**31 - 1)
            roll = random.Random(seed).randint(1, 100)

            record = self.repository.add_possession(
                {
                    "player_id": player_id,
                    "npc_id": npc_id,
                    "state": STATE_TAKEOVER,
                    "lock_until_tick": tick + config["lock_ticks"],
                    "suspicion_roll": roll,
                    "suspicion_threshold": threshold,
                    "seed": seed,
                }
            )
            entry = self._entry(record)
            self.events.emit(
                "possession_enter",
                {
                    "player_id": player_id,
                    "npc_id": npc_id,
                    "npc_name": entry["npc_name"],
                    "state": STATE_TAKEOVER,
                    "suspicion_roll": roll,
                    "suspicion_threshold": threshold,
                    "detected": entry["detected"],
                    "lock_until_tick": entry["lock_until_tick"],
                    "seed": seed,
                },
                player_id=player_id,
            )
            entry["message"] = (
                f"你接管了{entry['npc_name']}的躯体"
                + ("，旧识似乎起了疑心" if entry["detected"] else "")
            )
            return entry

    def advance(self, player_id: str) -> dict | None:
        """推进魂穿状态：takeover → proxy → remnant；玩家不存在返回 None。"""
        with self.repository.transaction():
            if self.repository.get_player(player_id) is None:
                return None
            active = self.repository.get_active_possession(player_id)
            if active is None:
                raise PossessionError("当前处于原生状态，无法推进")
            if active["state"] not in ADVANCE_MAP:
                raise PossessionError("残魂状态已到终点，无法继续推进")

            next_state = ADVANCE_MAP[active["state"]]
            updated = self.repository.update_possession(
                active["id"], {"state": next_state}
            )
            assert updated is not None
            entry = self._entry(updated)
            self.events.emit(
                "possession_advance",
                {
                    "player_id": player_id,
                    "npc_id": entry["npc_id"],
                    "from_state": active["state"],
                    "to_state": next_state,
                },
                player_id=player_id,
            )
            entry["message"] = f"魂魄进一步融入躯体：{next_state}"
            return entry

    def release(self, player_id: str) -> dict | None:
        """回归原生状态；残魂不可回归，抛 PossessionError。"""
        with self.repository.transaction():
            if self.repository.get_player(player_id) is None:
                return None
            active = self.repository.get_active_possession(player_id)
            if active is None:
                raise PossessionError("当前处于原生状态，无需回归")

            if active["state"] == STATE_REMNANT:
                raise PossessionError("残魂已无法回归原生")

            tick = self._current_tick()
            updated = self.repository.update_possession(
                active["id"], {"ended_tick": tick or 1}
            )
            assert updated is not None
            self.events.emit(
                "possession_end",
                {
                    "player_id": player_id,
                    "npc_id": active["npc_id"],
                    "from_state": active["state"],
                    "ended_tick": tick,
                },
                player_id=player_id,
            )
            return {
                "player_id": player_id,
                "state": STATE_NATIVE,
                "possession": None,
                "history": [
                    self._entry(record)
                    for record in self.repository.list_possession_history(
                        player_id, limit=5
                    )
                    if record["ended_tick"] > 0
                ],
                "message": "你收回魂魄，回归原生状态",
            }

    # ------------------------------------------------------------------ 内部
    def _current_tick(self) -> int:
        raw = self.repository.get_state("tick_seq")
        if raw is None:
            return 0
        try:
            return int(raw)
        except ValueError:
            return 0

    def _entry(self, record: dict) -> dict:
        npc = self.repository.get_npc(record["npc_id"])
        roll = int(record["suspicion_roll"])
        threshold = int(record["suspicion_threshold"])
        return {
            "possession_id": record["id"],
            "player_id": record["player_id"],
            "npc_id": record["npc_id"],
            "npc_name": npc.name if npc is not None else record["npc_id"],
            "state": record["state"],
            "lock_until_tick": record["lock_until_tick"],
            "suspicion_roll": roll,
            "suspicion_threshold": threshold,
            "detected": roll > threshold,
            "seed": record["seed"],
            "ended_tick": record["ended_tick"],
            "created_at": record["created_at"],
        }
