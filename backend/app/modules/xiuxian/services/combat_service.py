"""战斗服务：回合结算、确定性掷点与结构化战报。

规则（docs/项目整体排期表.md M4-03）：
- 所有数值由服务端计算：玩家攻击 = str//5，防御 = agi//5；NPC 攻击/防御来自内容配置；
- 每回合掷点由 `random.Random(f"{seed}:{round}:{salt}")` 生成，seed 落库即可复算整场战斗；
- 战报以结构化 log 落库（回合/行动方/伤害/剩余血量），叙事文本只由 log 模板渲染，不参与数值；
- 玩家击败 NPC 时立即写入死亡状态（status/died_tick/killer），死亡池由 M4-04 负责筛选；
- 玩家血量归零时写“身死”状态并结束战斗。
"""

from __future__ import annotations

import random
from datetime import datetime

from app.modules.xiuxian.models.xiuxian import Combat
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository

ACTIONS = ("attack", "defend", "flee")
DAMAGE_VARIANCE = 5
STAT_DIVISOR = 5
DEFEND_DAMAGE_RATIO = 2
FLEE_BASE_CHANCE = 50
FLEE_AGI_DIVISOR = 5
FLEE_MAX_CHANCE = 95


class CombatError(ValueError):
    """战斗规则违规（目标不可战、重复开战、无进行中战斗等）。"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class CombatService:
    """战斗领域服务：只依赖仓储与事件服务。"""

    def __init__(self, repository: XiuxianRepository, events=None) -> None:
        self.repository = repository
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    # ------------------------------------------------------------------ 查询
    def current(self, player_id: str) -> dict | None:
        """当前进行中的战斗；玩家不存在返回 None，无战斗返回 {'combat': None}。"""
        player = self.repository.get_player(player_id)
        if player is None:
            return None
        combat = self.repository.get_active_combat(player_id)
        if combat is None:
            return {"player_id": player_id, "combat": None}
        npc = self.repository.get_npc(combat.npc_id)
        return {"player_id": player_id, "combat": self._view(combat, player, npc)}

    # ------------------------------------------------------------------ 开始
    def start(
        self,
        player_id: str,
        npc_id: str,
        seed: int | None = None,
        modifiers: dict | None = None,
        witness: dict | None = None,
        story_context: dict | None = None,
    ) -> dict | None:
        """开始一场战斗；玩家不存在返回 None，规则违规抛 CombatError。

        V3 扩展：`modifiers` 保存残魂/旧伤/武器等战斗修正，`witness` 保存地点见证信息，
        `story_context` 仅随事件与战报留档，不参与任何数值判定。
        """
        modifiers = dict(modifiers or {})
        witness = dict(witness or {})
        story_context = dict(story_context or {})
        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return None
            npc = self.repository.get_npc(npc_id)
            if npc is None:
                raise CombatError("NPC 不存在")
            if player.hp <= 0:
                raise CombatError("你已身死，无法战斗")
            if npc.status != "alive":
                raise CombatError("目标已死亡")
            if self.repository.get_active_combat(player_id) is not None:
                raise CombatError("已有进行中的战斗")

            if seed is None:
                seed = random.SystemRandom().randint(1, 2**31 - 1)
            combat = self.repository.save_combat(
                Combat(
                    player_id=player_id,
                    npc_id=npc_id,
                    status="active",
                    player_hp=player.hp,
                    npc_hp=npc.hp,
                    round=1,
                    log=[],
                    seed=seed,
                    modifiers=modifiers,
                    witness=witness,
                    context=story_context,
                    created_at=_now(),
                )
            )
            self.events.emit(
                "combat_start",
                {
                    "player_id": player_id,
                    "npc_id": npc_id,
                    "npc_name": npc.name,
                    "player_hp": combat.player_hp,
                    "npc_hp": combat.npc_hp,
                    "seed": seed,
                    "modifiers": modifiers,
                    "witness": witness,
                    "story_context": story_context,
                },
                player_id=player_id,
            )
            return self._view(combat, player, npc)

    # ------------------------------------------------------------------ 回合
    def act(self, player_id: str, action: str) -> dict | None:
        """执行一个战斗回合；玩家不存在返回 None，规则违规抛 CombatError。"""
        if action not in ACTIONS:
            raise CombatError(f"不支持的行动：{action}")

        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return None
            combat = self.repository.get_active_combat(player_id)
            if combat is None:
                raise CombatError("没有进行中的战斗")
            npc = self.repository.get_npc(combat.npc_id)
            if npc is None:
                raise CombatError("对手不存在")

            round_no = combat.round
            log = list(combat.log)
            defending = action == "defend"
            player_attack = player.stats.get("str", 0) // STAT_DIVISOR
            player_defense = player.stats.get("agi", 0) // STAT_DIVISOR
            modifiers = combat.modifiers or {}
            witness = combat.witness or {}
            rib_wound = bool(modifiers.get("rib_wound"))
            kitchen_knife = bool(modifiers.get("kitchen_knife"))
            soul_bonus = max(0, int(modifiers.get("soul_bonus") or 0))
            witness_bonus = 1 if float(witness.get("multiplier") or 0) >= 1.0 else 0
            attack_bonus = (
                soul_bonus
                + (3 if rib_wound else 0)
                + (2 if kitchen_knife else 0)
                + witness_bonus
            )
            npc_attack_cut = 2 if rib_wound else 0

            if action == "attack":
                variance = self._roll(combat.seed, round_no, "player_dmg", 0, DAMAGE_VARIANCE)
                damage = max(1, player_attack + variance - npc.defense // 2 + attack_bonus)
                combat.npc_hp = max(0, combat.npc_hp - damage)
                log.append(
                    {
                        "round": round_no,
                        "actor": "player",
                        "action": "attack",
                        "damage": damage,
                        "bonus": attack_bonus,
                        "player_hp": combat.player_hp,
                        "npc_hp": combat.npc_hp,
                    }
                )
            elif action == "flee":
                chance = min(
                    FLEE_MAX_CHANCE,
                    FLEE_BASE_CHANCE + player.stats.get("agi", 0) // FLEE_AGI_DIVISOR,
                )
                roll = self._roll(combat.seed, round_no, "flee", 1, 100)
                escaped = roll <= chance
                log.append(
                    {
                        "round": round_no,
                        "actor": "player",
                        "action": "flee",
                        "success": escaped,
                        "roll": roll,
                        "chance": chance,
                    }
                )
                if escaped:
                    combat.status = "fled"
                    combat.round = round_no + 1
                    combat.log = log
                    saved = self.repository.save_combat(combat)
                    self.events.emit(
                        "combat_end",
                        {
                            "player_id": player_id,
                            "combat_id": saved.id,
                            "npc_id": npc.id,
                            "result": "fled",
                            "modifiers": modifiers,
                            "witness": witness,
                            "story_context": combat.context or {},
                        },
                        player_id=player_id,
                    )
                    return self._view(saved, player, npc)
            else:
                log.append(
                    {"round": round_no, "actor": "player", "action": "defend"}
                )

            if combat.npc_hp > 0 and combat.status == "active":
                variance = self._roll(combat.seed, round_no, "npc_dmg", 0, DAMAGE_VARIANCE)
                raw = max(1, npc.attack + variance - player_defense - npc_attack_cut)
                damage = max(1, raw // DEFEND_DAMAGE_RATIO) if defending else raw
                combat.player_hp = max(0, combat.player_hp - damage)
                log.append(
                    {
                        "round": round_no,
                        "actor": "npc",
                        "action": "attack",
                        "damage": damage,
                        "player_hp": combat.player_hp,
                        "npc_hp": combat.npc_hp,
                    }
                )

            if combat.npc_hp <= 0:
                combat.status = "player_win"
                npc.hp = 0
                npc.status = "dead"
                npc.died_tick = self._current_tick()
                npc.killer_type = "player"
                npc.killer_id = player.id
                self.repository.save_npc(npc)
            elif combat.player_hp <= 0:
                combat.status = "npc_win"
                player.hp = 0
                player.conditions = [
                    item
                    for item in player.conditions
                    if item.get("type") != "dead"
                ] + [{"type": "dead", "name": "身死"}]
            player.hp = combat.player_hp
            self.repository.save_player(player)

            combat.round = round_no + 1
            combat.log = log
            saved = self.repository.save_combat(combat)

            if combat.status == "player_win":
                self.events.emit(
                    "npc_death",
                    {
                        "npc_id": npc.id,
                        "name": npc.name,
                        "killer_type": "player",
                        "killer_id": player.id,
                        "died_tick": npc.died_tick,
                    },
                    player_id=player_id,
                )
                self.events.emit(
                    "combat_end",
                    {
                        "player_id": player_id,
                        "combat_id": saved.id,
                        "npc_id": npc.id,
                        "result": "player_win",
                        "rounds": saved.round - 1,
                        "modifiers": modifiers,
                        "witness": witness,
                        "story_context": combat.context or {},
                    },
                    player_id=player_id,
                )
            elif combat.status == "npc_win":
                self.events.emit(
                    "player_death",
                    {"player_id": player_id, "npc_id": npc.id},
                    player_id=player_id,
                )
                self.events.emit(
                    "combat_end",
                    {
                        "player_id": player_id,
                        "combat_id": saved.id,
                        "npc_id": npc.id,
                        "result": "npc_win",
                        "rounds": saved.round - 1,
                        "modifiers": modifiers,
                        "witness": witness,
                        "story_context": combat.context or {},
                    },
                    player_id=player_id,
                )
            return self._view(saved, player, npc)

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _roll(seed: int, round_no: int, salt: str, low: int, high: int) -> int:
        """按 seed + 回合 + 用途派生掷点，保证整场战斗可复算。"""
        rng = random.Random(f"{seed}:{round_no}:{salt}")
        return rng.randint(low, high)

    def _current_tick(self) -> int:
        raw = self.repository.get_state("tick_seq")
        if raw is None:
            return 0
        try:
            return int(raw)
        except ValueError:
            return 0

    def _view(self, combat: Combat, player, npc) -> dict:
        npc_name = npc.name if npc is not None else combat.npc_id
        return {
            "combat_id": combat.id,
            "player_id": combat.player_id,
            "npc_id": combat.npc_id,
            "npc_name": npc_name,
            "status": combat.status,
            "round": combat.round,
            "player_hp": combat.player_hp,
            "player_max_hp": player.max_hp,
            "npc_hp": combat.npc_hp,
            "npc_max_hp": npc.max_hp if npc is not None else 0,
            "seed": combat.seed,
            "modifiers": combat.modifiers or {},
            "witness": combat.witness or {},
            "log": combat.log,
            "narrative": self._narrate(combat.log, npc_name),
            "finished": combat.status != "active",
        }

    @staticmethod
    def _narrate(log: list[dict], npc_name: str) -> list[str]:
        """把结构化战报渲染为文本；文本不参与任何数值计算。"""
        lines: list[str] = []
        for entry in log:
            round_no = entry.get("round")
            actor = entry.get("actor")
            action = entry.get("action")
            if actor == "player" and action == "attack":
                lines.append(
                    f"第 {round_no} 回合：你出手命中，造成 {entry.get('damage')} 点伤害，"
                    f"{npc_name} 剩余 {entry.get('npc_hp')}"
                )
            elif actor == "player" and action == "defend":
                lines.append(f"第 {round_no} 回合：你凝神守势")
            elif actor == "player" and action == "flee":
                if entry.get("success"):
                    lines.append(f"第 {round_no} 回合：你抽身退走，脱离战斗")
                else:
                    lines.append(
                        f"第 {round_no} 回合：你试图脱身却未能甩开对手"
                        f"（掷点 {entry.get('roll')}/{entry.get('chance')}）"
                    )
            elif actor == "npc" and action == "attack":
                lines.append(
                    f"第 {round_no} 回合：{npc_name} 反击，你受到 {entry.get('damage')} 点伤害，"
                    f"剩余 {entry.get('player_hp')}"
                )
        return lines
