"""修炼服务：修为累积、每日上限与境界阈值判定。

规则（docs/项目整体排期表.md M4-01）：
- 修为只由服务端规则计算并落库，境界名称来自 content/realms.json；
- 每次修炼收益 = base_gain + 灵根(spi)/spirit_divisor + 当前境界序 * realm_bonus；
- 收益不会越过下一境界阈值，达到阈值后必须先突破（M4-02）才能继续累积；
- 每日收益上限记录在 player_daily，跨天自动归零，超限抛 CultivationError；
- 每次修炼写一条 cultivate 事件，payload 含本次收益与累计值。
"""

from __future__ import annotations

import random
from datetime import date

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_cultivation, load_realms

CHANCE_MIN = 5
CHANCE_MAX = 95


class CultivationError(ValueError):
    """修炼规则违规（每日上限、修为已满等）。"""


class CultivationService:
    """修为领域服务：只依赖仓储与内容配置，不调用 LLM。"""

    def __init__(self, repository: XiuxianRepository, events=None) -> None:
        self.repository = repository
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    # ------------------------------------------------------------------ 查询
    def view(self, player_id: str) -> dict | None:
        """修炼面板视图：修为、境界阈值、每日进度；玩家不存在返回 None。"""
        player = self.repository.get_player(player_id)
        if player is None:
            return None
        return self._build_view(player)

    # ------------------------------------------------------------------ 修炼
    def train(self, player_id: str) -> dict | None:
        """执行一次修炼；玩家不存在返回 None，规则违规抛 CultivationError。"""
        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return None

            config = load_cultivation()
            realm, next_realm = self._realm_pair(player.realm)
            if next_realm and player.cultivation >= next_realm["cultivation_required"]:
                raise CultivationError("修为已满，需先突破再继续修炼")

            day = date.today().isoformat()
            used = self.repository.get_daily_cultivation(player_id, day)
            if used >= config["daily_cap"]:
                raise CultivationError("今日修炼已达上限，明日再来")

            gain = (
                config["base_gain"]
                + player.stats.get("spi", 0) // config["spirit_divisor"]
                + realm["order"] * config["realm_bonus"]
            )
            remaining_daily = config["daily_cap"] - used
            gain = min(gain, remaining_daily)
            if next_realm:
                gain = min(
                    gain, next_realm["cultivation_required"] - player.cultivation
                )
            if gain <= 0:
                raise CultivationError("修为已满，需先突破再继续修炼")

            player.cultivation += gain
            self.repository.save_player(player)
            used_total = self.repository.add_daily_cultivation(player_id, day, gain)
            self.events.emit(
                "cultivate",
                {
                    "player_id": player_id,
                    "gained": gain,
                    "cultivation": player.cultivation,
                    "realm": player.realm,
                    "daily_used": used_total,
                    "daily_cap": config["daily_cap"],
                },
                player_id=player_id,
            )

            view = self._build_view(player)
            view["gained"] = gain
            view["message"] = f"潜心修炼，修为 +{gain}"
            return view

    # ------------------------------------------------------------------ 突破
    def breakthrough(self, player_id: str, seed: int | None = None) -> dict | None:
        """突破检定：概率、随机种子与掷点全部落库，可复算审计。

        seed 仅在测试或重放时显式传入；正常运行由 SystemRandom 生成并记录。
        """
        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return None

            realm, next_realm = self._realm_pair(player.realm)
            if next_realm is None:
                raise CultivationError("已是当前版本最高境界，无需突破")
            required = next_realm["cultivation_required"]
            if player.cultivation < required:
                raise CultivationError("修为不足，无法突破")

            config = load_cultivation()
            chance = max(
                CHANCE_MIN,
                min(
                    CHANCE_MAX,
                    config["breakthrough_base_chance"]
                    + player.stats.get("luk", 0)
                    // config["breakthrough_luck_divisor"],
                ),
            )
            if seed is None:
                seed = random.SystemRandom().randint(1, 2**31 - 1)
            rng = random.Random(seed)
            roll = rng.randint(1, 100)
            success = roll <= chance
            penalty = 0
            golden_finger: str | None = None

            if success:
                player.realm = next_realm["name"]
                player.cultivation = max(0, player.cultivation - required)
                if rng.randint(1, 100) <= config["golden_finger_chance"]:
                    golden_finger = rng.choice(config["golden_fingers"])
                    self.repository.save_golden_finger(player.id, golden_finger)
                event_type = "breakthrough"
            else:
                penalty = max(
                    1, required * config["breakthrough_fail_penalty_ratio"] // 100
                )
                player.cultivation = max(0, player.cultivation - penalty)
                event_type = "breakthrough_fail"

            self.repository.save_player(player)
            record = self.repository.add_breakthrough_record(
                {
                    "player_id": player.id,
                    "from_realm": realm["name"],
                    "to_realm": player.realm,
                    "success": success,
                    "chance": chance,
                    "roll": roll,
                    "seed": seed,
                    "penalty": penalty,
                    "golden_finger": golden_finger,
                }
            )
            self.events.emit(
                event_type,
                {
                    "player_id": player.id,
                    "from_realm": realm["name"],
                    "to_realm": player.realm,
                    "chance": chance,
                    "roll": roll,
                    "seed": seed,
                    "penalty": penalty,
                    "golden_finger": golden_finger,
                    "cultivation": player.cultivation,
                },
                player_id=player.id,
            )
            if golden_finger:
                self.events.emit(
                    "golden_finger",
                    {"player_id": player.id, "name": golden_finger, "seed": seed},
                    player_id=player.id,
                )

            message = (
                f"突破成功，境界提升至{player.realm}"
                if success
                else f"突破失败，修为 -{penalty}"
            )
            if golden_finger:
                message = f"{message}，觉醒金手指「{golden_finger}」"
            return {
                "ok": True,
                "success": success,
                "from_realm": realm["name"],
                "to_realm": player.realm,
                "realm": player.realm,
                "cultivation": player.cultivation,
                "chance": chance,
                "roll": roll,
                "seed": seed,
                "penalty": penalty,
                "golden_finger": golden_finger,
                "record_id": record["id"],
                "golden_fingers": self.repository.list_golden_fingers(player.id),
                "message": message,
            }

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _realms() -> list[dict]:
        return load_realms()

    def _realm_pair(self, realm_name: str) -> tuple[dict, dict | None]:
        """返回当前境界条目与下一境界条目；未知境界按第一层处理。"""
        realms = self._realms()
        current = next(
            (entry for entry in realms if entry["name"] == realm_name), realms[0]
        )
        index = realms.index(current)
        next_realm = realms[index + 1] if index + 1 < len(realms) else None
        return current, next_realm

    def _build_view(self, player) -> dict:
        config = load_cultivation()
        realm, next_realm = self._realm_pair(player.realm)
        required = next_realm["cultivation_required"] if next_realm else 0
        daily_used = self.repository.get_daily_cultivation(
            player.id, date.today().isoformat()
        )
        cultivation = player.cultivation
        percent = 0
        if required > 0:
            percent = min(100, max(0, cultivation * 100 // required))
        return {
            "player_id": player.id,
            "realm": player.realm,
            "order": realm["order"],
            "cultivation": cultivation,
            "required": required,
            "progress_percent": percent,
            "next_realm": next_realm["name"] if next_realm else "",
            "is_max_realm": next_realm is None,
            "can_breakthrough": bool(next_realm) and cultivation >= required,
            "daily_used": daily_used,
            "daily_cap": config["daily_cap"],
            "golden_fingers": self.repository.list_golden_fingers(player.id),
        }
