"""修炼服务：修为累积、每日上限与境界阈值判定。

规则（docs/项目整体排期表.md M4-01）：
- 修为只由服务端规则计算并落库，境界名称来自 content/realms.json；
- 每次修炼收益 = base_gain + 灵根(spi)/spirit_divisor + 当前境界序 * realm_bonus；
- 收益不会越过下一境界阈值，达到阈值后必须先突破（M4-02）才能继续累积；
- 每日收益上限记录在 player_daily，跨天自动归零，超限抛 CultivationError；
- 每次修炼写一条 cultivate 事件，payload 含本次收益与累计值。
"""

from __future__ import annotations

from datetime import date

from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_cultivation, load_realms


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
        }
