"""新手村 V3 剧情规则引擎：规则唯一权威，LLM 只做叙事翻译。

依据 docs/新手村剧情/新手村剧情-V3.0.md：
- 陈平魂穿开局、赵屠六阶段状态机、苏晚独立挂念/计划、石伯立场、残魂协作/反扑；
- 五条解法（忍让/硬刚/借刀/逃跑/邪道夺舍）、三层打脸与见证者乘数、离线节拍演化；
- 所有数值、阶段、计划、结局由本服务规则计算并落库，LLM 只根据结构化结果写台词。
"""

from __future__ import annotations

import hashlib
import random
from datetime import datetime

from app.modules.xiuxian.dto.xiuxian_dto import (
    ActionResultDTO,
    NpcBriefDTO,
    StoryActionOptionDTO,
    StoryActionResultDTO,
    StoryBeatDTO,
    StoryDilemmaDTO,
    StoryEndingDTO,
    StoryFactDTO,
    StoryLocationDTO,
    StorySoulDTO,
    StoryViewDTO,
)
from app.modules.xiuxian.models.xiuxian import InventoryEntry
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import (
    load_death,
    load_items,
    load_npcs,
    load_player,
    load_story,
)
from app.modules.xiuxian.services.dialogue_context import (
    INSIDE_STAGES,
    build_dialogue_context,
    resolve_scene_state,
)
from app.modules.xiuxian.services.ego_service import profession_for
from app.modules.xiuxian.services.llm_narrator import (
    FALLBACK_REPLY,
    attitude_label,
    sanitize,
    template_reply,
)
from app.modules.xiuxian.services.memory_service import build_memory_lines
from app.modules.xiuxian.services.talk_intent import is_identity_doubt

STORY_NPC_IDS = ("npc_suwan", "npc_zhaotu", "npc_shibo", "npc_zhaoda", "npc_zhaoer")
SOUL_COOP_ACTIONS = {
    "protect_suwan": 10,
    "scold_zhaotu": 8,
    "show_memory": 10,
    "hide_deed": 8,
    "ambush_zhaotu": 5,
    "use_soul_coop": 0,
}
SOUL_VIOLATION_ACTIONS = {
    "accept_terms": 15,
    "feign_obey": 15,
    "kneel": 25,
    "hand_over_suwan": 35,
    "sell_house": 30,
    "sign_indenture": 30,
}
YIELD_ACTIONS = ("accept_terms", "feign_obey", "kneel")
PUBLIC_LOCATIONS = ("village_entrance", "butcher_shop")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _clamp(value: int, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, int(value)))


class StoryService:
    """V3 新手村剧情规则引擎。"""

    def __init__(
        self,
        repository: XiuxianRepository,
        events=None,
        narrator=None,
        inventory_service=None,
        combat_service=None,
        possession_service=None,
    ) -> None:
        self.repository = repository
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events
        self.narrator = narrator
        self.inventory_service = inventory_service
        self.combat_service = combat_service
        self.possession_service = possession_service

    # ------------------------------------------------------------------ 内容与初始化
    def sync_content(self) -> int:
        config = load_story()
        initial_map = {
            "npc_zhaotu": dict(config["zhaotu"]["initial"]),
            "npc_suwan": dict(config["suwan"]["initial"]),
            "npc_shibo": dict(config["shibo"]["initial"]),
        }
        for npc_id, data in config.get("thugs", {}).items():
            initial_map[npc_id] = dict(data)
        created = 0
        for npc_id, data in initial_map.items():
            if self.repository.get_story_npc(npc_id) is None:
                self.repository.save_story_npc(npc_id, data)
                created += 1
        return created

    def _config(self) -> dict:
        return load_story()

    def _ensure_player(self, player_id: str) -> dict | None:
        if self.repository.get_player(player_id) is None:
            return None
        story = self.repository.get_story_player(player_id)
        if story is None:
            config = self._config()
            story = {
                "player_id": player_id,
                "scenario_version": config.get("scenario_version", "v3"),
                "location": "home",
                "opening_seen": False,
                "soul_sync": int(config["soul"].get("initial_sync", 35)),
                "soul_hostility": int(config["soul"].get("initial_hostility", 0)),
                "deviation": 0,
                "known_facts": [],
                "flags": {},
                "ending": None,
                "last_action_tick": 0,
                "last_seen_event_id": self.repository.latest_event_id() or 0,
                "updated_at": _now(),
            }
            self.repository.save_story_player(player_id, story)
        return story

    def _save_story(self, story: dict) -> None:
        story["updated_at"] = _now()
        self.repository.save_story_player(story["player_id"], story)

    def _ego_profile(self, player_id: str) -> dict:
        """读取原我档案；无档案时用默认原我兜底（不改库、不阻塞开局）。"""
        default = dict(self._config()["ego"]["default"])
        ego = self.repository.get_player_ego(player_id)
        if ego is None:
            return {**default, "entry_mode": "soul_possess", "extra": "", "skipped": True}
        return {
            "ego_name": ego.get("ego_name") or default["ego_name"],
            "past_life": ego.get("past_life") or default["past_life"],
            "personality": ego.get("personality") or default["personality"],
            "golden_finger": ego.get("golden_finger") or default["golden_finger"],
            "entry_mode": ego.get("entry_mode") or "soul_possess",
            "extra": ego.get("extra") or "",
            "skipped": bool(ego.get("skipped")),
        }

    def _render_opening_beats(self, config: dict, ego: dict) -> list[StoryBeatDTO]:
        """按原我档案替换开场占位符（逐项 replace，避免正文花括号冲突）。"""
        placeholders = (
            ("{ego_name}", str(ego.get("ego_name", ""))),
            ("{past_life}", str(ego.get("past_life", ""))),
            ("{personality}", str(ego.get("personality", ""))),
            ("{golden_finger}", str(ego.get("golden_finger", ""))),
        )
        beats: list[StoryBeatDTO] = []
        for beat in config["opening"]:
            data = dict(beat)
            text = str(data.get("text", ""))
            for placeholder, value in placeholders:
                if placeholder in text:
                    text = text.replace(placeholder, value)
            data["text"] = text
            beats.append(StoryBeatDTO(**data))
        return beats

    def _npc_data(self, npc_id: str) -> dict:
        data = self.repository.get_story_npc(npc_id)
        if data is None:
            config = self._config()
            defaults = {
                "npc_zhaotu": config["zhaotu"]["initial"],
                "npc_suwan": config["suwan"]["initial"],
                "npc_shibo": config["shibo"]["initial"],
            }
            data = dict(
                defaults.get(npc_id)
                or config.get("thugs", {}).get(npc_id)
                or {}
            )
            self.repository.save_story_npc(npc_id, data)
        return data

    def _save_npc_data(self, npc_id: str, data: dict) -> None:
        self.repository.save_story_npc(npc_id, data)

    def _current_tick(self) -> int:
        raw = self.repository.get_state("tick_seq")
        try:
            return int(raw) if raw is not None else 0
        except ValueError:
            return 0

    def _flag(self, story: dict, key: str, default=None):
        return (story.get("flags") or {}).get(key, default)

    def _set_flag(self, story: dict, key: str, value) -> None:
        flags = dict(story.get("flags") or {})
        flags[key] = value
        story["flags"] = flags

    # ------------------------------------------------------------------ 挂念与上下文
    def main_worry(self, npc_id: str) -> dict | None:
        config = self._config()
        if npc_id == "npc_zhaotu":
            z = self._npc_data("npc_zhaotu")
            z_npc = self.repository.get_npc("npc_zhaotu")
            if z_npc is not None and z_npc.status != "alive":
                return None
            stage = z.get("stage", "debt_collection")
            return {
                "key": stage,
                "title": config["zhaotu"]["stage_labels"].get(stage, "逼债"),
                "hint": config["zhaotu"]["stage_lines"].get(stage, ""),
                "stress": "贪婪",
            }
        if npc_id == "npc_suwan":
            s = self._npc_data("npc_suwan")
            plan = s.get("plan", "none")
            return {
                "key": "suwan_survive",
                "title": "活下去，保住清白与这个家",
                "hint": config["suwan"]["plan_lines"].get(plan, "苏晚死死挡在你身前。"),
                "stress": "惊惧" if s.get("fear", 0) >= 60 else "隐忍",
            }
        if npc_id == "npc_shibo":
            sh = self._npc_data("npc_shibo")
            stance = sh.get("stance", "neutral")
            title = "儿子欠债被赵屠拿捏" if stance in ("neutral", "fear") else "守住村口秩序，别出人命"
            return {
                "key": "shibo_order",
                "title": title,
                "hint": "他按着旧柴刀守在村口，目光在赵屠与陈家之间来回。",
                "stress": config["shibo"]["stance_labels"].get(stance, "中立"),
            }
        if npc_id in ("npc_zhaoda", "npc_zhaoer"):
            return {
                "key": "thug_follow",
                "title": "跟着赵屠讨债起哄",
                "hint": "他时不时偷瞄赵屠的脸色，也打量着你。",
                "stress": "观望",
            }
        return None

    def secondary_worry(self, npc_id: str) -> dict | None:
        if npc_id != "npc_suwan":
            return None
        s = self._npc_data("npc_suwan")
        suspicion = int(s.get("suspicion", 0))
        if suspicion >= 45:
            hint = "她开始怀疑，眼前这个人还是不是原来的陈平。"
        elif suspicion >= 30:
            hint = "她偷偷打量你的眼神，像在确认什么。"
        else:
            hint = "她希望你还是原来那个陈平。"
        return {
            "key": "suwan_confirm_husband",
            "title": "确认丈夫还是不是原来那个人",
            "hint": hint,
            "stress": "疑心" if suspicion >= 30 else "牵挂",
        }

    def worry_for(self, npc_id: str) -> dict | None:
        return self.main_worry(npc_id)

    def inspect_mood(self, npc_id: str) -> str:
        """观察卡片用的安全情绪标签：只给定性词，不带数值与内部挂念。"""
        npc = self.repository.get_npc(npc_id)
        if npc is None:
            return ""
        if npc.status != "alive":
            return "已经故去"
        if npc_id == "npc_suwan":
            s = self._npc_data("npc_suwan")
            labels: list[str] = []
            fear = int(s.get("fear", 0))
            if fear >= 70:
                labels.append("惊惧")
            elif fear >= 40:
                labels.append("不安")
            if int(s.get("suspicion", 0)) > 0:
                labels.append("戒备")
            if int(s.get("trust", 0)) >= 65:
                labels.append("信任")
            return "、".join(labels[:2])
        if npc_id == "npc_zhaotu":
            stage = str(self._npc_data("npc_zhaotu").get("stage", "debt_collection"))
            return {
                "debt_collection": "不耐",
                "humiliate_and_test": "轻蔑",
                "degrade_and_take": "逼迫",
                "violent_force": "凶狠",
                "vendetta": "阴狠",
                "dead_or_retreat": "已退走",
            }.get(stage, "")
        if npc_id == "npc_shibo":
            stance = str(self._npc_data("npc_shibo").get("stance", "neutral"))
            return {
                "neutral": "中立",
                "sympathy": "同情",
                "fear": "畏惧",
                "persuaded": "信服",
                "hostile": "敌对",
            }.get(stance, "")
        return ""

    def prompt_context(self, player_id: str, npc_id: str, action_result=None) -> dict:
        story = self._ensure_player(player_id)
        if story is None:
            return {}
        return build_dialogue_context(
            self.repository,
            player_id,
            npc_id,
            story_service=self,
            action_result=action_result,
        )

    # ------------------------------------------------------------------ 事实/残魂/苏晚/石伯
    def _unlock_fact(self, story: dict, key: str) -> bool:
        facts = list(story.get("known_facts") or [])
        if key in facts:
            return False
        facts.append(key)
        story["known_facts"] = facts
        return True

    def _soul_adjust(self, story: dict, delta: int, reason: str) -> list[str]:
        texts: list[str] = []
        if delta:
            before = int(story.get("soul_sync", 35))
            story["soul_sync"] = _clamp(before + delta)
            config = self._config()["soul"]
            thresholds = config.get("flash_thresholds", [])
            facts_order = config.get("flash_priority", [])
            crossed = [t for t in thresholds if before < t <= story["soul_sync"]]
            for _ in crossed:
                for fact_key in facts_order:
                    if fact_key not in (story.get("known_facts") or []):
                        self._unlock_fact(story, fact_key)
                        cfg_facts = {f["key"]: f for f in self._config()["facts"]}
                        label = cfg_facts.get(fact_key, {}).get("label", fact_key)
                        text = f"残魂一阵翻涌，你脑海里忽然浮起一段记忆：{label}。"
                        texts.append(text)
                        self._emit(
                            "soul_echo",
                            {"player_id": story["player_id"], "fact": fact_key, "text": text},
                            player_id=story["player_id"],
                        )
                        break
        if delta > 0:
            self._emit(
                "soul_echo",
                {"player_id": story["player_id"], "delta": delta, "reason": reason},
                player_id=story["player_id"],
            )
        return texts

    def _soul_backlash(self, story: dict, reason: str) -> list[str]:
        config = self._config()["soul"]
        story["soul_hostility"] = _clamp(int(story.get("soul_hostility", 0)) + 30)
        story["soul_sync"] = _clamp(int(story.get("soul_sync", 35)) - 20)
        story["deviation"] = _clamp(int(story.get("deviation", 0)) + 20)
        hp_loss = int(config.get("backlash_hp", 10))
        player = self.repository.get_player(story["player_id"])
        if player is not None:
            player.hp = max(1, player.hp - hp_loss)
            self.repository.save_player(player)
        line = "晚娘，别跟他们走！" if reason in ("hand_over_suwan", "accept_terms", "feign_obey") else "这屋不能卖！"
        text = f"残魂猛地反扑，你头痛欲裂，喉咙里不受控制地挤出声音：「{line}」（气血 -{hp_loss}）"
        self._emit(
            "soul_backlash",
            {"player_id": story["player_id"], "reason": reason, "text": text, "hp_loss": hp_loss},
            player_id=story["player_id"],
        )
        # 赵屠警觉、苏晚震动
        z = self._npc_data("npc_zhaotu")
        z["suspicion_of_player"] = _clamp(int(z.get("suspicion_of_player", 10)) + 10)
        self._save_npc_data("npc_zhaotu", z)
        s = self._npc_data("npc_suwan")
        s["suspicion"] = _clamp(int(s.get("suspicion", 20)) + 10)
        s["trust"] = _clamp(int(s.get("trust", 60)) - 10)
        self._save_npc_data("npc_suwan", s)
        return [text]

    def _update_suwan_plan(self, s: dict, z: dict, story: dict | None = None) -> list[str]:
        """按变量刷新苏晚计划，返回计划变化后的提示句。"""
        texts: list[str] = []
        trust = int(s.get("trust", 60))
        fear = int(s.get("fear", 70))
        suspicion = int(s.get("suspicion", 20))
        resolve = int(s.get("resolve", 40))
        stage = z.get("stage", "debt_collection")
        plan = s.get("plan", "none")
        new_plan = plan
        if plan in ("flee_with_player", "poison"):
            pass
        elif trust >= 65 and suspicion <= 40 and stage in ("humiliate_and_test", "degrade_and_take"):
            new_plan = "feign_obey"
        elif trust < 35 and fear >= 70:
            new_plan = "self_sacrifice" if trust < 25 else "hide_scissors"
        elif stage in ("degrade_and_take", "violent_force") and fear >= 75:
            new_plan = "hide_scissors"
        if new_plan != plan:
            s["plan"] = new_plan
            s["plan_ticks"] = 0
            line = self._config()["suwan"]["plan_lines"].get(new_plan, "")
            if line:
                texts.append(line)
        if suspicion >= 45 and plan == "none":
            texts.append("苏晚眼神一暗，悄悄把手往袖中缩了缩。")
        return texts

    def _update_shibo_stance(self, stance: str, delta: int) -> str:
        order = ["hostile", "fear", "neutral", "sympathy", "persuaded"]
        index = order.index(stance) if stance in order else 2
        new_index = max(0, min(len(order) - 1, index + delta))
        return order[new_index]

    def _witness_multiplier(self, story: dict, config: dict | None = None) -> float:
        config = config or self._config()
        locations = {loc["id"]: loc for loc in config["locations"]}
        location = story.get("location", "home")
        weight = float(locations.get(location, {}).get("witness_weight", 1.0))
        return config["witness"]["public_multiplier"] if weight >= 1.0 else config["witness"]["private_multiplier"]

    def _combat_witness(self, story: dict, config: dict) -> dict:
        location = story.get("location", "home")
        locations = {loc["id"]: loc for loc in config["locations"]}
        loc = locations.get(location, {})
        weight = float(loc.get("witness_weight", 1.0))
        return {
            "location": location,
            "name": loc.get("name", location),
            "weight": weight,
            "multiplier": self._witness_multiplier(story, config),
            "public": weight >= 1.0,
        }

    def _combat_modifiers(self, player_id: str, story: dict) -> dict:
        """V3 战斗修正：残魂同步、赵屠左肋旧伤、厨刀与残魂协作底牌。"""
        facts = set(story.get("known_facts") or [])
        sync = int(story.get("soul_sync", 35))
        coop = bool(self._flag(story, "soul_coop_active"))
        effective_sync = max(sync, 70) if coop else sync
        soul_bonus = 4 if effective_sync >= 70 else 2 if effective_sync >= 45 else 0
        if coop:
            soul_bonus += 2
        return {
            "soul_sync": sync,
            "soul_bonus": soul_bonus,
            "soul_coop": coop,
            "rib_wound": "zhaotu_rib_wound" in facts,
            "kitchen_knife": self._has_item(player_id, "item_kitchen_knife"),
        }

    def _face_slap(
        self, player_id: str, story: dict, tier: int, reason: str, text: str
    ) -> str:
        multiplier = self._witness_multiplier(story)
        outcome = {
            1: "赵屠挂了彩，却没倒下，眼里只剩狠意。",
            2: "村里的风向变了，赵屠再不能一手遮天。",
            3: "赵屠倒下，在场的人四散退开，这口气终于出了。",
        }.get(tier, "")
        report = f"{text}{outcome}" if outcome and outcome not in text else text
        payload = {
            "player_id": player_id,
            "tier": tier,
            "reason": reason,
            "witness_multiplier": multiplier,
            "location": story.get("location", "home"),
            "text": report,
        }
        self._emit("face_slap", payload, player_id=None)
        self._set_flag(story, "last_face_slap_tier", tier)
        return report

    def _emit(self, event_type: str, payload: dict, player_id: str | None = None):
        return self.events.emit(event_type, payload, player_id=player_id)

    def _set_ending(self, player_id: str, story: dict, key: str, text: str = "") -> str:
        config = self._config()
        ending = config["endings"].get(key, {})
        story["ending"] = key
        self._emit(
            "story_ending",
            {
                "player_id": player_id,
                "ending": key,
                "title": ending.get("title", key),
                "summary": ending.get("summary", ""),
                "text": text or ending.get("summary", ""),
            },
            player_id=player_id,
        )
        return ending.get("summary", "") or text

    # ------------------------------------------------------------------ 玩家行动
    def apply_action(
        self,
        player_id: str,
        action: str,
        params: dict | None = None,
        seed: int | None = None,
    ) -> StoryActionResultDTO:
        params = dict(params or {})
        with self.repository.transaction():
            story = self._ensure_player(player_id)
            if story is None:
                raise KeyError("玩家不存在")
            config = self._config()
            label = self._action_label(action, params)
            combat_actions = ("combat_action", "combat_attack", "combat_defend", "combat_flee")
            possess_after_defeat = (
                action == "attempt_possess_zhaotu"
                and story.get("ending") == "zhaotu_defeated"
                and bool(self._flag(story, "zhaotu_dead_by_other"))
            )
            if story.get("ending") and action not in combat_actions and not possess_after_defeat:
                return StoryActionResultDTO(
                    ok=False,
                    action=action,
                    label=label,
                    rule_text="新手村这一段已经落幕。",
                    source="rule",
                    state_changed=False,
                )
            if action == "ack_opening":
                story["opening_seen"] = True
                self._save_story(story)
                return StoryActionResultDTO(
                    ok=True, action="ack_opening", label="开场", rule_text="", source="rule",
                    state_changed=True,
                )

            handler = getattr(self, f"_act_{action}", None)
            if handler is None:
                return StoryActionResultDTO(
                    ok=False, action=action, label=action,
                    rule_text="你现在做不了这件事。", source="rule", state_changed=False,
                )
            try:
                result = handler(player_id, story, config, params, seed)
            except ValueError as error:
                return StoryActionResultDTO(
                    ok=False, action=action, label=label, rule_text=str(error),
                    source="rule", state_changed=False,
                )

            if result.get("ok", True):
                story["last_action_tick"] = self._current_tick()
                story["opening_seen"] = True
                if not result.get("delay_acted", False):
                    self._set_flag(story, "delay_turns", 0)
            self._save_story(story)
            if result.get("ok", True):
                self._emit(
                    "story_action",
                    {
                        "player_id": player_id,
                        "action": action,
                        "label": label,
                        "rule_text": result.get("rule_text", ""),
                        "scene_text": result.get("scene_text", ""),
                        "state_changed": bool(result.get("state_changed", True)),
                    },
                    player_id=player_id,
                )
                # 玩家自己刚触发的事件不应算作离线回归摘要
                latest_event = self.repository.latest_event_id() or 0
                if latest_event > int(story.get("last_seen_event_id", 0) or 0):
                    story["last_seen_event_id"] = latest_event
                    self._save_story(story)
            dto = StoryActionResultDTO(
                ok=bool(result.get("ok", True)),
                action=action,
                label=label,
                rule_text=str(result.get("rule_text", "")),
                brief=str(result.get("brief", "")),
                speaker_npc_id=str(result.get("speaker_npc_id", "")),
                source="rule",
                state_changed=bool(result.get("state_changed", True)),
                intent=action,
                relation_delta=int(result.get("relation_delta", 0)),
                llm_narrate=bool(result.get("llm_narrate", False)),
                scene_text=str(result.get("scene_text", "")),
                debug=result.get("debug", {}),
            )
            if dto.ok and dto.llm_narrate:
                self._narrate(dto, story, config)
            return dto

    def _action_label(self, action: str, params: dict) -> str:
        labels = {
            "move": "移动",
            "search_house": "搜屋",
            "look_around": "环顾四周",
            "listen_outside": "凝神细听门外",
            "meditate": "打坐",
            "recall_soul_memory": "回忆原主旧伤",
            "probe_suwan_sleeve": "试探苏晚袖口",
            "probe_npc_items": "试探随身物品",
            "hide_deed": "藏地契",
            "show_memory": "说起原主记忆",
            "protect_suwan": "护住苏晚",
            "scold_zhaotu": "喝骂赵屠",
            "refuse": "拒给",
            "pay_money": "交钱",
            "accept_terms": "应下条件",
            "feign_obey": "假意顺从",
            "kneel": "跪地求饶",
            "expose_zhaotu": "揭发赵屠",
            "ask_shibo": "求助石伯",
            "pay_son_debt": "替石伯儿子还债",
            "bribe_shibo": "给石伯塞钱",
            "collude_suwan": "与苏晚合计",
            "prepare_poison": "把毒草交给苏晚",
            "gather_poison_herb": "采毒草",
            "bribe_thug": "收买喽啰",
            "provoke_thugs": "挑拨喽啰",
            "ambush_zhaotu": "偷袭赵屠",
            "fight_zhaotu": "硬拼赵屠",
            "combat_action": "战斗行动",
            "combat_attack": "出拳强攻",
            "combat_defend": "架臂防守",
            "combat_flee": "抽身逃跑",
            "suwan_strike": "示意苏晚动手",
            "use_soul_coop": "残魂协作",
            "hand_over_suwan": "交出苏晚",
            "sell_house": "卖掉祖屋",
            "sign_indenture": "签卖身契",
            "flee_alone": "独自逃跑",
            "flee_with_suwan": "带苏晚逃跑",
            "attempt_possess_zhaotu": "尝试魂穿赵屠",
        }
        label = labels.get(action, action)
        if action == "pay_money":
            label = f"交出 {params.get('amount', 10)} 灵石"
        return label

    # ---- 场景/搜屋
    def _act_move(self, player_id, story, config, params, seed):
        target = str(params.get("location", ""))
        locations = {loc["id"]: loc for loc in config["locations"]}
        if target not in locations:
            raise ValueError("去不了那个地方。")
        if target == story.get("location"):
            return {"ok": False, "rule_text": "你已经在这里了。", "state_changed": False}
        story["location"] = target
        loc = locations[target]
        return {
            "rule_text": f"你来到{loc['name']}。{loc.get('description', '')}",
            "state_changed": True,
        }

    def _grant_item(self, player_id: str, item_id: str) -> None:
        if self.inventory_service is None:
            from app.modules.xiuxian.services.inventory_service import InventoryService

            self.inventory_service = InventoryService(self.repository, self.events)
        self.inventory_service.grant(player_id, item_id, 1)

    def _has_item(self, player_id: str, item_id: str) -> bool:
        entry = self.repository.get_inventory_entry(player_id, item_id)
        return entry is not None and entry.quantity > 0

    def _remove_item(self, player_id: str, item_id: str, quantity: int = 1) -> bool:
        entry = self.repository.get_inventory_entry(player_id, item_id)
        if entry is None or entry.quantity < quantity:
            return False
        self.repository.save_inventory_entry(
            InventoryEntry(player_id=player_id, item_id=item_id, quantity=entry.quantity - quantity)
        )
        return True

    def _act_search_house(self, player_id, story, config, params, seed):
        if story.get("location", "home") != "home":
            raise ValueError("只有回到土屋才能翻找。")
        target = str(params.get("target", "room"))
        texts: list[str] = []
        scene_text = ""
        changed = False
        delay_acted = False
        if target == "survey":
            crack = config.get("clues", {}).get("clue_stove_crack", "灶台后的砖缝似乎松过，像是能撬开。")
            if self._flag(story, "surveyed_house"):
                texts.append(f"能藏东西的地方没变：灶台后头、旧木箱、灶间角落。{crack}")
            else:
                self._set_flag(story, "surveyed_house", True)
                self._set_flag(story, "clue_stove_crack", True)
                changed = True
                texts.append(f"一张破木床、一口旧灶台、一只旧木箱。{crack}")
            scene_text = self._delay_pressure_locked(player_id, story, config)
            delay_acted = True
        elif target == "stove":
            if self._unlock_fact(story, "deed_location"):
                texts.append("你摸到灶台后的暗格，里面果然压着地契。")
            else:
                texts.append("灶台暗格已经空了。")
            if not self._flag(story, "found_deed") and not self._has_item(player_id, "item_land_deed"):
                self._grant_item(player_id, "item_land_deed")
                self._set_flag(story, "found_deed", True)
                changed = True
                texts.append("获得【地契】。")
        elif target == "trunk":
            self._unlock_fact(story, "hidden_savings")
            if not self._flag(story, "found_savings"):
                self._set_flag(story, "found_savings", True)
                player = self.repository.get_player(player_id)
                if player is not None:
                    player.spirit_stones += 40
                    self.repository.save_player(player)
                changed = True
                texts.append("旧木箱底压着一小袋碎银，倒出来约值 40 灵石。")
            else:
                texts.append("旧木箱已经被你翻空了。")
        else:
            if not self._flag(story, "found_knife"):
                self._set_flag(story, "found_knife", True)
                self._grant_item(player_id, "item_kitchen_knife")
                changed = True
                texts.append("你在灶间摸到一把磨得发亮的旧厨刀，握在手里沉甸甸的。")
            else:
                texts.append("屋里能用的家伙已经被你拿走了。")
        result = {
            "rule_text": "".join(texts),
            "scene_text": scene_text,
            "state_changed": changed or bool(scene_text),
            "llm_narrate": False,
            "delay_acted": delay_acted,
            "debug": {"target": target},
        }
        return result

    def _threat_stage(self) -> str:
        if not self._zhaotu_alive():
            return ""
        z = self._npc_data("npc_zhaotu")
        stage = str(z.get("stage", "debt_collection"))
        if stage in ("debt_collection", "humiliate_and_test", "degrade_and_take", "violent_force"):
            return stage
        return ""

    def _act_look_around(self, player_id, story, config, params, seed):
        location = story.get("location", "home")
        clues = config.get("clues", {})
        crack = clues.get("clue_stove_crack", "灶台后的砖缝似乎松过，像是能撬开。")
        newly_found = False
        if location == "village_entrance":
            text = "老槐树下，石伯按刀守着村口，远处村道空荡荡的。"
        elif location == "butcher_shop":
            text = "肉铺案板油光发亮，赵大赵二在门口晃悠，朝土屋方向张望。"
        else:
            scene = resolve_scene_state(self.repository, player_id, config)
            door_note = (
                "破木门歪在一边，赵屠已经闯进屋里。"
                if scene["door_broken"]
                else "门板被踹得发颤。" if scene["zhaotu_zone"] != "dead" else "屋里静得发闷。"
            )
            text = f"一张破木床、一口旧灶台，{door_note}{crack}"
            newly_found = not self._flag(story, "clue_stove_crack")
            self._set_flag(story, "surveyed_house", True)
            self._set_flag(story, "clue_stove_crack", True)
        look_line = str(profession_for(self._ego_profile(player_id)).get("look_line", "") or "")
        if look_line and look_line not in text:
            text = text + look_line
        pressure = self._delay_pressure_locked(player_id, story, config)
        return {
            "rule_text": text,
            "scene_text": pressure,
            "state_changed": bool(pressure) or newly_found,
            "llm_narrate": False,
            "delay_acted": True,
        }

    def _act_listen_outside(self, player_id, story, config, params, seed):
        location = story.get("location", "home")
        newly_found = False
        window_clue = config.get("clues", {}).get(
            "clue_window_unwatched", "后窗那边没人守，或许留着一条退路。"
        )
        if location == "village_entrance":
            text = "巡夜的梆子声远远传来，村道上没有别的动静。"
        elif location == "butcher_shop":
            text = "肉铺里传来剁骨声和赵大赵二的低声说笑。"
        else:
            scene = resolve_scene_state(self.repository, player_id, config)
            stage = self._threat_stage()
            if scene["zhaotu_zone"] == "dead":
                text = "门外只剩风声和远远的犬吠。"
            elif scene["door_broken"] or stage in ("degrade_and_take", "violent_force"):
                text = (
                    "赵屠在屋里磕着刀鞘，赵大赵二守在破门旁。"
                    if stage == "violent_force"
                    else "破木门歪在一边，屋里传来赵屠不耐烦的一声哼。"
                )
            elif stage in ("debt_collection", "humiliate_and_test"):
                text = "门外脚步来回挪动，赵屠骂了一声，门板跟着震了一下。" + window_clue
                newly_found = not self._flag(story, "clue_window_unwatched")
                self._set_flag(story, "clue_window_unwatched", True)
            else:
                text = "门外只剩风声和远远的犬吠。"
        pressure = self._delay_pressure_locked(player_id, story, config)
        return {
            "rule_text": text,
            "scene_text": pressure,
            "state_changed": bool(pressure) or newly_found,
            "llm_narrate": False,
            "delay_acted": True,
        }

    def _act_meditate(self, player_id, story, config, params, seed):
        stage = self._threat_stage()
        if stage and story.get("location", "home") == "home":
            scene = resolve_scene_state(self.repository, player_id, config)
            where = "屋里" if scene["door_broken"] else "门外"
            text = f"{where}杀机迫在眉睫，气血翻涌，你根本静不下心吐纳。强行引气只会让胸口伤势更重。"
        else:
            text = "你试着盘膝吐纳，心神却难以安定，只得作罢。"
        pressure = self._delay_pressure_locked(player_id, story, config)
        return {
            "rule_text": text,
            "scene_text": pressure,
            "state_changed": bool(pressure),
            "llm_narrate": False,
            "delay_acted": True,
        }

    def _act_recall_soul_memory(self, player_id, story, config, params, seed):
        if self._unlock_fact(story, "zhaotu_rib_wound"):
            self._set_flag(story, "clue_zhaotu_rib", True)
            text = (
                "残魂在识海里猛地一撞，模糊的画面钉在赵屠挥拳那瞬："
                "他左肋总下意识往里收，像是护着一处旧伤。画面一闪就断了。"
            )
            changed = True
        else:
            text = "残魂低低震了一下，那段关于左肋的画面已经模糊不清。"
            changed = False
        pressure = self._delay_pressure_locked(player_id, story, config)
        return {
            "rule_text": text,
            "scene_text": pressure,
            "state_changed": changed or bool(pressure),
            "llm_narrate": False,
            "delay_acted": True,
        }

    def _act_probe_suwan_sleeve(self, player_id, story, config, params, seed):
        s = self._npc_data("npc_suwan")
        unlocked = self._unlock_fact(story, "suwan_blade")
        if unlocked:
            self._set_flag(story, "clue_suwan_sleeve", True)
            text = "你借着搀扶的动作碰了碰她袖口，里面有一截硬物轮廓……像是剪药的短刃。"
            s["suspicion"] = _clamp(int(s.get("suspicion", 20)) + 5)
            self._save_npc_data("npc_suwan", s)
        else:
            text = "她把手往袖里又缩了缩，低声说：「别碰，外头还有人。」"
        pressure = self._delay_pressure_locked(player_id, story, config)
        return {
            "rule_text": text,
            "scene_text": pressure,
            "state_changed": unlocked or bool(pressure),
            "llm_narrate": False,
            "delay_acted": True,
        }

    def _present_npc_ids(self, story: dict, config: dict) -> list[str]:
        """当前地点在场的 NPC id 列表；view() 与试探动作共用同一口径。"""
        alive_zhaotu = self._zhaotu_alive()
        suwan_status = self._get_world_flag("suwan_status") or self._flag(
            story, "suwan_status", "alive"
        )
        actor_ids_by_loc = {
            "home": ["npc_suwan"]
            + (["npc_zhaotu", "npc_zhaoda", "npc_zhaoer"] if alive_zhaotu else []),
            "village_entrance": ["npc_shibo"],
            "butcher_shop": (
                ["npc_zhaotu", "npc_zhaoda", "npc_zhaoer"] if alive_zhaotu else []
            ),
        }
        if suwan_status != "alive" and "npc_suwan" in actor_ids_by_loc["home"]:
            actor_ids_by_loc["home"].remove("npc_suwan")
        return list(actor_ids_by_loc.get(story.get("location", "home"), []))

    def _act_probe_npc_items(self, player_id, story, config, params, seed):
        from app.modules.xiuxian.services.inspect_service import BODY_SLOTS

        target = str(params.get("target_npc_id") or params.get("npc_id") or "")
        npc = self.repository.get_npc(target)
        if npc is None:
            raise ValueError("这里没有这个人。")
        if npc.status != "alive":
            raise ValueError("对方已经故去。")
        if target not in self._present_npc_ids(story, config):
            raise ValueError("对方不在这里。")

        profile = getattr(npc, "profile", None) or {}
        gender = str(profile.get("gender", "") or "")
        pronoun = "她" if gender == "女" else "他" if gender == "男" else "对方"
        known_facts = set(story.get("known_facts") or [])

        loadout: dict = {}
        for entry in load_npcs():
            if entry.get("id") == target:
                loadout = entry.get("loadout") or {}
                break
        items_by_id = {entry["id"]: entry for entry in load_items()}
        dynamic_rows = self.repository.list_npc_items(target)
        known_dynamic = self.repository.get_npc_item_knowledge(player_id, target)

        text = ""
        found = False
        for slot_key, slot_label in BODY_SLOTS:
            for static_item in loadout.get(slot_key) or []:
                if static_item.get("tier", "open") != "concealed":
                    continue
                requires = str(static_item.get("requires", ""))
                if requires in known_facts:
                    continue
                self._unlock_fact(story, requires)
                known_facts.add(requires)
                probe_line = str(static_item.get("probe_line", "") or "").strip()
                if probe_line:
                    text = probe_line
                else:
                    desc = str(static_item.get("desc", "") or "").strip()
                    suffix = f"：{desc}" if desc else ""
                    text = (
                        f"你借机留意了{pronoun}的{slot_label}，"
                        f"发现{static_item.get('name', '')}{suffix}。"
                    )
                found = True
                break
            if found:
                break
            for row in dynamic_rows:
                if row.get("slot", "carry") != slot_key:
                    continue
                if not row.get("concealed"):
                    continue
                item_key = f"item:{row['id']}"
                if row.get("giver_player_id") == player_id or item_key in known_dynamic:
                    continue
                meta = items_by_id.get(row["item_id"])
                if meta is None:
                    continue
                self.repository.set_npc_item_known(player_id, target, item_key, "probe")
                desc = str(meta.get("description", "") or "").strip()
                suffix = f"：{desc}" if desc else ""
                text = (
                    f"你借着近身的机会留意了{pronoun}的{slot_label}，"
                    f"发现{meta.get('name', '')}（×{int(row.get('quantity', 1))}）{suffix}。"
                )
                found = True
                break
            if found:
                break

        if found:
            if target == "npc_suwan":
                s = self._npc_data("npc_suwan")
                s["suspicion"] = _clamp(int(s.get("suspicion", 20)) + 5)
                self._save_npc_data("npc_suwan", s)
        else:
            text = f"你留意了一圈，{pronoun}身上再没有别的藏得住的物件。"
        pressure = self._delay_pressure_locked(player_id, story, config)
        return {
            "rule_text": text,
            "scene_text": pressure,
            "state_changed": found or bool(pressure),
            "llm_narrate": False,
            "delay_acted": True,
        }

    def _apply_zhaotu_stage(
        self,
        story: dict | None,
        z: dict,
        config: dict,
        new_stage: str,
        reason: str,
        *,
        aggression_add: int = 0,
        suspicion_add: int = 0,
        tick_seq: int | None = None,
        player_id: str | None = None,
    ) -> tuple[str, object]:
        """统一推进赵屠阶段：首次入屋时破门并入屋，后续不再重复破门文案。"""
        old_stage = str(z.get("stage", "debt_collection"))
        door_before = bool(
            (story is not None and self._flag(story, "door_broken"))
            or old_stage in INSIDE_STAGES
            or self._get_world_flag("home_taken")
        )
        enters_inside = new_stage in INSIDE_STAGES and not door_before
        if enters_inside and story is not None:
            self._set_flag(story, "door_broken", True)
        z["stage"] = new_stage
        if aggression_add:
            z["aggression"] = _clamp(int(z.get("aggression", 55)) + int(aggression_add))
        if suspicion_add:
            z["suspicion_of_player"] = _clamp(
                int(z.get("suspicion_of_player", 10)) + int(suspicion_add)
            )
        z["patience"] = int(config["zhaotu"]["initial"].get("patience", 3))
        z["violence_ticks"] = 0
        self._save_npc_data("npc_zhaotu", z)
        stage_line = config["zhaotu"]["stage_lines"].get(new_stage, "")
        if enters_inside:
            door_lines = config["zhaotu"].get("door_pressure") or []
            breach = door_lines[-1] if door_lines else "破木门被一脚踹开，赵屠带着赵大、赵二闯了进来"
            text = f"{breach} {stage_line}"
        elif new_stage in INSIDE_STAGES:
            text = f"赵屠在屋里脸色一沉：{stage_line}"
        else:
            text = stage_line
        payload = {
            "npc_id": "npc_zhaotu",
            "stage": new_stage,
            "stage_label": config["zhaotu"]["stage_labels"].get(new_stage, ""),
            "text": text,
            "reason": reason,
        }
        if tick_seq is not None:
            payload["tick_seq"] = tick_seq
        event = self._emit("zhaotu_escalate", payload, player_id=player_id)
        return text, event

    def _emit_pressure_warning(self, payload: dict, player_id: str | None = None):
        """同一条门外/屋内压迫文案不连续重复发射。"""
        latest = self.repository.latest_event_id() or 0
        if latest > 0:
            events = self.repository.list_events(before=latest + 1, limit=12)
            for event in reversed(events):
                if event.type == "zhaotu_warning" and str((event.payload or {}).get("text") or "") == payload.get("text"):
                    return None
        return self._emit("zhaotu_warning", payload, player_id=player_id)

    def _pressure_text(self, config: dict, key: str, count: int, fallback: str) -> str:
        texts = config["zhaotu"].get(key) or []
        if not texts:
            return fallback
        return texts[min(max(0, count - 1), len(texts) - 1)]

    def _delay_pressure_locked(self, player_id: str, story: dict, config: dict) -> str:
        """土屋真实倒计时：门外最多 2 次递进拖延，第 3 次破门入屋；入屋后短回合逼签/拉人。"""
        if story.get("ending"):
            return ""
        if story.get("location", "home") != "home":
            return ""
        if not self._zhaotu_alive():
            return ""
        z = self._npc_data("npc_zhaotu")
        stage = str(z.get("stage", "debt_collection"))
        if stage not in ("debt_collection", "humiliate_and_test", "degrade_and_take"):
            return ""
        count = int(self._flag(story, "delay_turns", 0)) + 1
        door_broken = bool(
            self._flag(story, "door_broken")
            or stage in INSIDE_STAGES
            or self._get_world_flag("home_taken")
        )
        if door_broken:
            if count <= 2:
                self._set_flag(story, "delay_turns", count)
                text = self._pressure_text(
                    config, "inside_pressure", count,
                    "赵屠在屋里把刀鞘往桌上一磕：「别磨蹭，出来回话！」",
                )
                self._emit_pressure_warning(
                    {"npc_id": "npc_zhaotu", "stage": stage, "text": text, "reason": "linger"},
                    player_id=None,
                )
                return text
            self._set_flag(story, "delay_turns", 0)
            esc = config["zhaotu"]["yield_escalation"].get("degrade_and_take")
            if not esc:
                return ""
            new_stage, aggression_add, suspicion_add = esc
            text, _event = self._apply_zhaotu_stage(
                story, z, config, new_stage, "linger",
                aggression_add=aggression_add, suspicion_add=suspicion_add,
            )
            s = self._npc_data("npc_suwan")
            s["fear"] = _clamp(int(s.get("fear", 70)) + 10)
            plan_texts = self._update_suwan_plan(s, z, story)
            self._save_npc_data("npc_suwan", s)
            if plan_texts:
                self._emit(
                    "suwan_state",
                    {"npc_id": "npc_suwan", "plan": s.get("plan"), "text": plan_texts[0]},
                    player_id=None,
                )
                text += " " + plan_texts[0]
            return text

        if count <= 2:
            self._set_flag(story, "delay_turns", count)
            z["patience"] = max(1, int(z.get("patience", 3)) - 1)
            self._save_npc_data("npc_zhaotu", z)
            text = self._pressure_text(
                config, "door_pressure", count,
                "赵屠又踹了一脚门板：「还在里头嘀咕？滚出来！」",
            )
            self._emit_pressure_warning(
                {"npc_id": "npc_zhaotu", "stage": stage, "text": text, "reason": "linger"},
                player_id=None,
            )
            return text

        # 第 3 次拖延：门板塌开，赵屠带人进屋，直接进入屋内阶段，不再停在门外复读
        self._set_flag(story, "delay_turns", 0)
        z["patience"] = 0
        self._save_npc_data("npc_zhaotu", z)
        text, _event = self._apply_zhaotu_stage(
            story, z, config, "degrade_and_take", "linger",
            aggression_add=15, suspicion_add=15,
        )
        s = self._npc_data("npc_suwan")
        s["fear"] = _clamp(int(s.get("fear", 70)) + 10)
        plan_texts = self._update_suwan_plan(s, z, story)
        self._save_npc_data("npc_suwan", s)
        if plan_texts:
            self._emit(
                "suwan_state",
                {"npc_id": "npc_suwan", "plan": s.get("plan"), "text": plan_texts[0]},
                player_id=None,
            )
            text += " " + plan_texts[0]
        return text

    def apply_delay_pressure(
        self, player_id: str, npc_id: str | None = None, message: str = ""
    ) -> str:
        """普通对话/拖延行为推进时间压力；返回场景反馈文本（无压迫时为空串）。"""
        with self.repository.transaction():
            story = self._ensure_player(player_id)
            if story is None:
                return ""
            config = self._config()
            text = self._delay_pressure_locked(player_id, story, config)
            if text:
                self._save_story(story)
                latest_event = self.repository.latest_event_id() or 0
                if latest_event > int(story.get("last_seen_event_id", 0) or 0):
                    story["last_seen_event_id"] = latest_event
                    self._save_story(story)
            return text

    def apply_identity_doubt(
        self, player_id: str, npc_id: str, message: str
    ) -> ActionResultDTO | None:
        """玩家质疑/否认原主身份的规则后果：苏晚怀疑、残魂关系碎片、赵屠更嚣张。"""
        if not is_identity_doubt(message):
            return None
        with self.repository.transaction():
            story = self._ensure_player(player_id)
            if story is None or story.get("ending"):
                return None
            config = self._config()
            doubt = config["zhaotu"].get("identity_doubt", {})
            texts: list[str] = []
            if npc_id == "npc_suwan":
                s = self._npc_data("npc_suwan")
                s["suspicion"] = _clamp(int(s.get("suspicion", 20)) + 10)
                s["trust"] = _clamp(int(s.get("trust", 60)) - 5)
                z = self._npc_data("npc_zhaotu")
                plan_texts = self._update_suwan_plan(s, z, story)
                self._save_npc_data("npc_suwan", s)
                texts.append(doubt.get("suwan", "苏晚后退半步，手护住袖口，惊疑地盯着你。"))
                memory_text = doubt.get(
                    "soul_memory",
                    "残魂猛地一撞：她是苏晚，你刚过门的妻；门外是昨天打死你的赵屠。",
                )
                texts.append(memory_text)
                self._emit(
                    "soul_echo",
                    {"player_id": player_id, "text": memory_text},
                    player_id=player_id,
                )
                if plan_texts:
                    self._emit(
                        "suwan_state",
                        {"npc_id": "npc_suwan", "plan": s.get("plan"), "text": plan_texts[0]},
                        player_id=None,
                    )
            else:
                texts.append(
                    doubt.get("other", "对方脚步一顿，眼神里多了几分戒备，没再把你当成原来的陈平。")
                )
            scene = resolve_scene_state(self.repository, player_id, config)
            if npc_id != "npc_zhaotu" and scene["zhaotu_zone"] in ("outside", "inside"):
                texts.append(doubt.get("zhaotu", "门外赵屠嗤笑一声：「装什么傻？」"))
            story["deviation"] = _clamp(int(story.get("deviation", 0) or 0) + 10)
            self._save_story(story)
            text = " ".join(texts)
            return ActionResultDTO(
                intent="identity_doubt",
                label="身份质疑",
                text=text,
                brief=text,
                state_changed=True,
            )

    def _act_hide_deed(self, player_id, story, config, params, seed):
        if not self._has_item(player_id, "item_land_deed"):
            raise ValueError("你手里没有地契。")
        if self._flag(story, "deed_hidden"):
            return {"ok": False, "rule_text": "地契已经藏好了。", "state_changed": False}
        self._set_flag(story, "deed_hidden", True)
        echoes = self._soul_adjust(story, SOUL_COOP_ACTIONS["hide_deed"], "hide_deed")
        text = "你把地契重新塞进灶台暗格，用柴灰盖好。"
        return {
            "rule_text": text + "".join(echoes),
            "state_changed": True,
            "llm_narrate": False,
        }

    # ---- 护人/骂人/记忆
    def _act_protect_suwan(self, player_id, story, config, params, seed):
        s = self._npc_data("npc_suwan")
        s["trust"] = _clamp(int(s.get("trust", 60)) + 10)
        s["resolve"] = _clamp(int(s.get("resolve", 40)) + 5)
        s["fear"] = _clamp(int(s.get("fear", 70)) - 5)
        self._save_npc_data("npc_suwan", s)
        echoes = self._soul_adjust(story, SOUL_COOP_ACTIONS["protect_suwan"], "protect_suwan")
        s_plan = self._update_suwan_plan(s, self._npc_data("npc_zhaotu"), story)
        self._save_npc_data("npc_suwan", s)
        self._emit(
            "suwan_state",
            {
                "npc_id": "npc_suwan",
                "trust": s["trust"],
                "fear": s["fear"],
                "resolve": s["resolve"],
                "text": s_plan[0] if s_plan else "你挡在苏晚身前，她攥紧的指节松了半分。",
            },
            player_id=None,
        )
        text = "你撑起身子，挡在苏晚身前。她怔了一下，攥紧的指节松了半分。"
        return {
            "rule_text": text + "".join(s_plan) + "".join(echoes),
            "brief": "玩家挡在苏晚身前护住她，苏晚信任上升。",
            "speaker_npc_id": "npc_suwan",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_scold_zhaotu(self, player_id, story, config, params, seed):
        z = self._npc_data("npc_zhaotu")
        if not self._zhaotu_alive():
            raise ValueError("赵屠已经不在了。")
        z["aggression"] = _clamp(int(z.get("aggression", 55)) + 8)
        z["suspicion_of_player"] = _clamp(int(z.get("suspicion_of_player", 10)) + 5)
        self._save_npc_data("npc_zhaotu", z)
        self._set_flag(story, "defiant_tone", True)
        echoes = self._soul_adjust(story, SOUL_COOP_ACTIONS["scold_zhaotu"], "scold_zhaotu")
        return {
            "rule_text": "你盯着赵屠，一字一句骂了回去。" + "".join(echoes),
            "brief": "玩家当面喝骂赵屠，态度强硬。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_show_memory(self, player_id, story, config, params, seed):
        target = str(params.get("target_npc_id", "npc_suwan"))
        if target not in ("npc_suwan", "npc_shibo"):
            raise ValueError("你只能对熟人说这些。")
        texts: list[str] = []
        if target == "npc_suwan":
            s = self._npc_data("npc_suwan")
            s["trust"] = _clamp(int(s.get("trust", 60)) + 8)
            s["suspicion"] = _clamp(int(s.get("suspicion", 20)) - 10)
            s["resolve"] = _clamp(int(s.get("resolve", 40)) + 5)
            texts.append("你低声说起只有陈平才知道的旧事，苏晚的眼泪一下涌出来，又硬生生憋了回去。")
            self._save_npc_data("npc_suwan", s)
            self._emit(
                "suwan_state",
                {
                    "npc_id": "npc_suwan",
                    "trust": s["trust"],
                    "suspicion": s["suspicion"],
                    "resolve": s["resolve"],
                    "text": "你低声说起只有陈平才知道的旧事，苏晚的眼泪涌出来，又硬生生憋了回去。",
                },
                player_id=None,
            )
        else:
            sh = self._npc_data("npc_shibo")
            if self._unlock_fact(story, "shibo_debt"):
                texts.append("你提起父亲当年在村口救过石伯一命，石伯按刀的手抖了一下。")
            else:
                texts.append("你旧事重提，石伯沉默着别开了脸。")
            before = sh.get("stance", "neutral")
            if before not in ("hostile", "fear"):
                sh["stance"] = self._update_shibo_stance(before, 1)
            self._save_npc_data("npc_shibo", sh)
            if sh.get("stance") != before:
                self._emit("shibo_stance", {"npc_id": "npc_shibo", "from": before, "to": sh["stance"], "text": "石伯听你把话说完，按刀的手松了些。"}, player_id=None)
            texts.append(f"石伯的立场：{config['shibo']['stance_labels'].get(sh['stance'], sh['stance'])}。")
        echoes = self._soul_adjust(story, SOUL_COOP_ACTIONS["show_memory"], "show_memory")
        return {
            "rule_text": "".join(texts) + "".join(echoes),
            "brief": "玩家说出只有原主才知道的旧事。",
            "speaker_npc_id": target,
            "state_changed": True,
            "llm_narrate": True,
        }

    # ---- 赵屠讨债/升级
    def _zhaotu_alive(self) -> bool:
        npc = self.repository.get_npc("npc_zhaotu")
        return npc is not None and npc.status == "alive"

    def _zhaotu_warning_or_notice(self, z: dict, config: dict) -> str:
        if z.get("stage") in ("debt_collection", "humiliate_and_test", "degrade_and_take"):
            return "（每个阶段都留着你周旋的余地。）"
        return ""

    def _act_refuse(self, player_id, story, config, params, seed):
        if not self._zhaotu_alive():
            raise ValueError("赵屠已经不在了。")
        z = self._npc_data("npc_zhaotu")
        z["patience"] = max(0, int(z.get("patience", 3)) - 1)
        self._save_npc_data("npc_zhaotu", z)
        patience_hint = "赵屠的耐心正在耗尽，下一拍可能就会发作。" if z["patience"] <= 1 else f"赵屠的耐心还剩 {z['patience']} 分。"
        return {
            "rule_text": f"你咬紧牙关，一文不给。{patience_hint}",
            "brief": "玩家拒绝交出灵石。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_pay_money(self, player_id, story, config, params, seed):
        if not self._zhaotu_alive():
            raise ValueError("赵屠已经不在了。")
        z = self._npc_data("npc_zhaotu")
        if int(z.get("debt_remaining", 0)) <= 0:
            raise ValueError("欠条上的钱已经结清了，赵屠却还没有走的意思。")
        player = self.repository.get_player(player_id)
        if player is None:
            raise KeyError("玩家不存在")
        amount = int(params.get("amount", 10) or 10)
        if amount <= 0:
            raise ValueError("交出的灵石数量不对。")
        if player.spirit_stones < amount:
            raise ValueError("你身上的灵石不够。")
        amount = min(amount, int(z.get("debt_remaining", amount)))
        player.spirit_stones -= amount
        self.repository.save_player(player)
        z["debt_remaining"] = max(0, int(z.get("debt_remaining", 0)) - amount)
        z["aggression"] = _clamp(int(z.get("aggression", 55)) + 10)
        texts = [f"你把 {amount} 块灵石放到桌上。赵屠掂了掂，嘴角一撇。"]
        escalated = False
        if self._flag(story, "defiant_tone"):
            z["suspicion_of_player"] = _clamp(int(z.get("suspicion_of_player", 10)) + 10)
            z["patience"] = int(config["zhaotu"]["initial"].get("patience", 3))
            texts.append("他盯着你看了半晌，收了钱，却没有立刻翻脸。")
        else:
            esc = config["zhaotu"]["yield_escalation"].get(z.get("stage", "debt_collection"))
            if esc:
                new_stage, aggression_add, suspicion_add = esc
                text, _event = self._apply_zhaotu_stage(
                    story,
                    z,
                    config,
                    new_stage,
                    "yield",
                    aggression_add=aggression_add,
                    suspicion_add=suspicion_add,
                )
                escalated = True
                texts.append(text)
        s = self._npc_data("npc_suwan")
        s["trust"] = _clamp(int(s.get("trust", 60)) - 5)
        s["fear"] = _clamp(int(s.get("fear", 70)) + 5)
        plan_texts = self._update_suwan_plan(s, z, story)
        texts.extend(plan_texts)
        if plan_texts:
            self._emit(
                "suwan_state",
                {"npc_id": "npc_suwan", "plan": s.get("plan"), "text": plan_texts[0]},
                player_id=None,
            )
        self._save_npc_data("npc_suwan", s)
        self._save_npc_data("npc_zhaotu", z)
        return {
            "rule_text": "".join(texts),
            "brief": f"玩家交出 {amount} 块灵石，赵屠的气焰发生变化。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": True,
            "debug": {"stage": z["stage"], "debt_remaining": z["debt_remaining"], "escalated": escalated},
        }

    def _yield_escalate(self, player_id, story, config, kind: str) -> dict:
        if not self._zhaotu_alive():
            raise ValueError("赵屠已经不在了。")
        z = self._npc_data("npc_zhaotu")
        stage = z.get("stage", "debt_collection")
        texts: list[str] = []
        esc = config["zhaotu"]["yield_escalation"].get(stage)
        if esc:
            new_stage, aggression_add, suspicion_add = esc
            text, _event = self._apply_zhaotu_stage(
                story,
                z,
                config,
                new_stage,
                kind,
                aggression_add=aggression_add,
                suspicion_add=suspicion_add,
            )
            texts.append(text)
        else:
            z["aggression"] = _clamp(int(z.get("aggression", 55)) + 15)
            texts.append("赵屠冷笑一声，把条件又加了一层。")
        s = self._npc_data("npc_suwan")
        s["trust"] = _clamp(int(s.get("trust", 60)) - 15)
        s["fear"] = _clamp(int(s.get("fear", 70)) + 10)
        s["suspicion"] = _clamp(int(s.get("suspicion", 20)) + 10)
        plan_texts = self._update_suwan_plan(s, z, story)
        texts.extend(plan_texts)
        if plan_texts:
            self._emit(
                "suwan_state",
                {"npc_id": "npc_suwan", "plan": s.get("plan"), "text": plan_texts[0]},
                player_id=None,
            )
        self._save_npc_data("npc_suwan", s)
        self._save_npc_data("npc_zhaotu", z)
        violation = SOUL_VIOLATION_ACTIONS.get(kind, 15)
        if violation:
            story["deviation"] = _clamp(int(story.get("deviation", 0)) + violation)
            texts.extend(self._soul_backlash(story, kind))
        return {
            "rule_text": "".join(texts),
            "brief": "玩家选择退让，赵屠得寸进尺。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": True,
            "debug": {"stage": z["stage"], "aggression": z["aggression"]},
        }

    def _act_accept_terms(self, player_id, story, config, params, seed):
        return self._yield_escalate(player_id, story, config, "accept_terms")

    def _act_feign_obey(self, player_id, story, config, params, seed):
        return self._yield_escalate(player_id, story, config, "feign_obey")

    def _act_kneel(self, player_id, story, config, params, seed):
        return self._yield_escalate(player_id, story, config, "kneel")

    # ---- 石伯/喽啰
    def _act_ask_shibo(self, player_id, story, config, params, seed):
        sh = self._npc_data("npc_shibo")
        stance = sh.get("stance", "neutral")
        texts: list[str] = []
        if stance in ("persuaded", "sympathy"):
            if not self._has_item(player_id, "item_road_pass"):
                self._grant_item(player_id, "item_road_pass")
                texts.append("石伯从怀里摸出半块路引，塞进你手里：「从村口走，别回头。」")
            else:
                texts.append("石伯点了点头：「路引你收好，村口我给你拖着。」")
            self._set_flag(story, "shibo_will_testify", True)
        elif stance == "hostile":
            texts.append("石伯冷着脸挡在村口：「你的闲事，我管不了。」")
        elif stance == "fear":
            texts.append("石伯压低声音：「赵屠的事，我一个老头子掺和不起。」")
        else:
            texts.append("石伯按着柴刀上下打量你：「陈平？你欠赵屠的债，村里谁不知道。」")
        return {
            "rule_text": "".join(texts),
            "brief": "玩家向石伯求助。",
            "speaker_npc_id": "npc_shibo",
            "state_changed": bool(texts),
            "llm_narrate": True,
            "debug": {"stance": stance},
        }

    def _act_pay_son_debt(self, player_id, story, config, params, seed):
        player = self.repository.get_player(player_id)
        if player is None:
            raise KeyError("玩家不存在")
        sh = self._npc_data("npc_shibo")
        if sh.get("stance") == "persuaded":
            return {"ok": False, "rule_text": "石伯已经站在你这边了。", "state_changed": False}
        if player.spirit_stones < 20:
            raise ValueError("你拿不出二十块灵石。")
        player.spirit_stones -= 20
        self.repository.save_player(player)
        sh["stance"] = "persuaded"
        self._save_npc_data("npc_shibo", sh)
        self._emit("shibo_stance", {"npc_id": "npc_shibo", "from": "neutral", "to": "persuaded", "text": "石伯攥着灵石，半晌，重重叹了口气。"}, player_id=None)
        text = "你替石伯儿子还了二十块灵石。石伯攥着灵石，半晌，重重叹了口气：「这村口的路引，我替你留着。」"
        self._face_slap(player_id, story, 2, "shibo_persuaded", "石伯当众松了口，不再一味躲着赵屠。")
        return {
            "rule_text": text,
            "brief": "玩家替石伯儿子还债，石伯被说服。",
            "speaker_npc_id": "npc_shibo",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_bribe_shibo(self, player_id, story, config, params, seed):
        player = self.repository.get_player(player_id)
        if player is None:
            raise KeyError("玩家不存在")
        sh = self._npc_data("npc_shibo")
        if sh.get("stance") in ("persuaded", "hostile"):
            return {"ok": False, "rule_text": "石伯不吃这一套。", "state_changed": False}
        if player.spirit_stones < 10:
            raise ValueError("你拿不出十块灵石。")
        player.spirit_stones -= 10
        self.repository.save_player(player)
        before = sh.get("stance", "neutral")
        sh["stance"] = self._update_shibo_stance(before, 1)
        self._save_npc_data("npc_shibo", sh)
        self._emit("shibo_stance", {"npc_id": "npc_shibo", "from": before, "to": sh["stance"], "text": "石伯把灵石推回来一半，脸色缓了些。"}, player_id=None)
        return {
            "rule_text": "你往石伯手里塞了十块灵石，他的脸色缓了一些。",
            "brief": "玩家试图收买石伯。",
            "speaker_npc_id": "npc_shibo",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_expose_zhaotu(self, player_id, story, config, params, seed):
        if story.get("location", "home") not in PUBLIC_LOCATIONS:
            raise ValueError("这事得当着村里人的面说才管用。")
        sh = self._npc_data("npc_shibo")
        texts = ["你当着众人的面，把赵屠放印子钱、逼债夺人的事一件件抖了出来。"]
        before = sh.get("stance", "neutral")
        if before not in ("hostile",):
            sh["stance"] = self._update_shibo_stance(before, 2)
            self._save_npc_data("npc_shibo", sh)
            self._emit("shibo_stance", {"npc_id": "npc_shibo", "from": before, "to": sh["stance"], "text": "石伯往前迈了一步，挡在赵屠面前。"}, player_id=None)
            texts.append("石伯往前迈了一步：「赵屠，村里不是你一个人的天下。」")
            self._face_slap(player_id, story, 2, "public_expose", "村民围了过来，石伯当众顶了赵屠一句，舆论转向。")
        else:
            texts.append("可石伯别开了脸，没人敢接你的话。")
        if self._zhaotu_alive():
            z = self._npc_data("npc_zhaotu")
            z["patience"] = max(0, int(z.get("patience", 3)) - 1)
            z["suspicion_of_player"] = _clamp(int(z.get("suspicion_of_player", 10)) + 10)
            self._save_npc_data("npc_zhaotu", z)
        return {
            "rule_text": "".join(texts),
            "brief": "玩家在公开场合揭露赵屠。",
            "speaker_npc_id": "npc_shibo",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_bribe_thug(self, player_id, story, config, params, seed):
        target = str(params.get("target_npc_id", "npc_zhaoda"))
        if target not in ("npc_zhaoda", "npc_zhaoer"):
            raise ValueError("赵屠手下只有赵大、赵二。")
        player = self.repository.get_player(player_id)
        if player is None:
            raise KeyError("玩家不存在")
        data = self._npc_data(target)
        if data.get("bribed"):
            return {"ok": False, "rule_text": "他已经收过你的好处了。", "state_changed": False}
        if player.spirit_stones < 10:
            raise ValueError("你拿不出十块灵石。")
        player.spirit_stones -= 10
        self.repository.save_player(player)
        data["bribed"] = True
        data["loyalty"] = _clamp(int(data.get("loyalty", 60)) - 35)
        self._save_npc_data(target, data)
        name = "赵大" if target == "npc_zhaoda" else "赵二"
        self._emit("thug_event", {"npc_id": target, "event": "bribed", "text": f"{name}掂着灵石，眼神开始躲闪。"}, player_id=None)
        return {
            "rule_text": f"你塞给{name}十块灵石，他掂了掂，眼神开始躲闪。",
            "brief": f"玩家收买{name}。",
            "speaker_npc_id": target,
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_provoke_thugs(self, player_id, story, config, params, seed):
        texts = []
        for target, name in (("npc_zhaoda", "赵大"), ("npc_zhaoer", "赵二")):
            data = self._npc_data(target)
            data["loyalty"] = _clamp(int(data.get("loyalty", 60)) - 15)
            self._save_npc_data(target, data)
            texts.append(f"{name}被你几句话挑得脸上挂不住")
        self._set_flag(story, "thugs_conflict", True)
        self._emit("thug_event", {"event": "provoked", "text": "赵大和赵二互相瞪了一眼，脚步都慢了半拍。"}, player_id=None)
        return {
            "rule_text": "；".join(texts) + "，两人当着赵屠的面起了口角。",
            "brief": "玩家挑拨赵大赵二内讧。",
            "speaker_npc_id": "npc_zhaoda",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _thugs_effective(self) -> bool:
        for target in ("npc_zhaoda", "npc_zhaoer"):
            data = self._npc_data(target)
            if not data.get("bribed") and int(data.get("loyalty", 60)) >= 35:
                return True
        return False

    # ---- 苏晚合谋/毒草
    def _act_collude_suwan(self, player_id, story, config, params, seed):
        s = self._npc_data("npc_suwan")
        if int(s.get("trust", 60)) < 60 or int(s.get("suspicion", 20)) > 40:
            raise ValueError("苏晚还没有完全信你。")
        plan = str(params.get("plan", "feign_obey"))
        if plan not in ("feign_obey", "flee_with_player"):
            plan = "feign_obey"
        if plan == "flee_with_player" and not self._has_item(player_id, "item_road_pass"):
            raise ValueError("没有路引，带不走苏晚。")
        s["plan"] = plan
        s["resolve"] = _clamp(int(s.get("resolve", 40)) + 10)
        s["plan_ticks"] = 0
        self._save_npc_data("npc_suwan", s)
        self._emit("suwan_state", {"npc_id": "npc_suwan", "plan": plan, "text": "苏晚凑近你，低声应下了你的打算。"}, player_id=None)
        line = config["suwan"]["plan_lines"].get(plan, "")
        return {
            "rule_text": f"你和苏晚低声合计了几句。{line}",
            "brief": "玩家与苏晚合谋。",
            "speaker_npc_id": "npc_suwan",
            "state_changed": True,
            "llm_narrate": True,
            "debug": {"plan": plan},
        }

    def _act_gather_poison_herb(self, player_id, story, config, params, seed):
        if story.get("location") != "village_entrance":
            raise ValueError("村口阴湿处才有那种毒草。")
        if self._flag(story, "gathered_poison"):
            return {"ok": False, "rule_text": "附近能用的毒草已经被你采完了。", "state_changed": False}
        self._set_flag(story, "gathered_poison", True)
        self._grant_item(player_id, "item_poison_herb")
        return {
            "rule_text": "你在村口背阴的石缝里采到一株毒草。",
            "state_changed": True,
            "llm_narrate": False,
        }

    def _act_prepare_poison(self, player_id, story, config, params, seed):
        if not self._has_item(player_id, "item_poison_herb"):
            raise ValueError("你身上没有毒草。")
        s = self._npc_data("npc_suwan")
        s["plan"] = "poison"
        s["resolve"] = _clamp(int(s.get("resolve", 40)) + 10)
        self._save_npc_data("npc_suwan", s)
        self._remove_item(player_id, "item_poison_herb", 1)
        self.repository.add_npc_item(
            "npc_suwan",
            "item_poison_herb",
            quantity=1,
            slot="carry",
            concealed=True,
            giver_player_id=player_id,
        )
        self._emit("suwan_state", {"npc_id": "npc_suwan", "plan": "poison", "text": "苏晚把毒草收进袖袋，低声说知道该怎么用。"}, player_id=None)
        return {
            "rule_text": "你把毒草交给苏晚。她捻了捻草叶，眼神冷了下来：" + config["suwan"]["plan_lines"]["poison"],
            "brief": "玩家把毒草交给苏晚，苏晚准备下毒。",
            "speaker_npc_id": "npc_suwan",
            "state_changed": True,
            "llm_narrate": True,
        }

    # ---- 偷袭/硬刚/暗杀
    def _roll(self, seed, salt: str, sides: int = 100) -> int:
        if seed is not None:
            return random.Random(f"{seed}:{salt}").randint(1, sides)
        digest = hashlib.sha256(salt.encode("utf-8")).digest()
        return int.from_bytes(digest[:4], "big") % sides + 1

    def _act_ambush_zhaotu(self, player_id, story, config, params, seed):
        if not self._zhaotu_alive():
            raise ValueError("赵屠已经不在了。")
        knife = self._has_item(player_id, "item_kitchen_knife")
        known_wound = "zhaotu_rib_wound" in (story.get("known_facts") or [])
        soul_buff = int(story.get("soul_sync", 35)) >= int(config["soul"].get("sync_buff_threshold", 70))
        coop = bool(self._flag(story, "soul_coop_active"))
        if not (knife or known_wound or soul_buff or coop):
            raise ValueError("你手里没有趁手的家伙，也抓不住他的破绽。")
        chance = 35 + (20 if knife else 0) + (15 if known_wound else 0) + (15 if soul_buff else 0) + (40 if coop else 0)
        roll = self._roll(seed, f"{player_id}:ambush:{self._current_tick()}")
        self._set_flag(story, "soul_coop_active", False)
        if roll <= chance:
            z = self._npc_data("npc_zhaotu")
            z["aggression"] = _clamp(int(z.get("aggression", 55)) - 10)
            if coop:
                self._kill_zhaotu(player_id, story, "player", player_id, "残魂协作下的致命偷袭")
                text = "残魂与你同时发力，你一刀扎进赵屠左肋旧伤。他瞪大眼睛，重重倒了下去。"
                return {
                    "rule_text": text,
                    "brief": "玩家在残魂协作下偷袭得手，赵屠倒下。",
                    "speaker_npc_id": "npc_zhaotu",
                    "state_changed": True,
                    "llm_narrate": True,
                    "debug": {"roll": roll, "chance": chance},
                }
            z["stage"] = "vendetta"
            z["patience"] = int(config["zhaotu"]["initial"].get("patience", 3))
            self._save_npc_data("npc_zhaotu", z)
            slap = self._face_slap(player_id, story, 1, "ambush_zhaotu", "赵屠捂着左肋退开半步，脸上第一次露出痛色。")
            return {
                "rule_text": f"你趁赵屠不备，狠狠给了他一下。{slap}",
                "brief": "玩家偷袭赵屠得手，赵屠挂彩并转入报复阶段。",
                "speaker_npc_id": "npc_zhaotu",
                "state_changed": True,
                "llm_narrate": True,
                "debug": {"roll": roll, "chance": chance},
            }
        z = self._npc_data("npc_zhaotu")
        z["stage"] = "violent_force"
        z["aggression"] = _clamp(int(z.get("aggression", 55)) + 10)
        z["suspicion_of_player"] = _clamp(int(z.get("suspicion_of_player", 10)) + 20)
        z["violence_ticks"] = 0
        self._save_npc_data("npc_zhaotu", z)
        player = self.repository.get_player(player_id)
        if player is not None:
            player.hp = max(1, player.hp - 20)
            self.repository.save_player(player)
        self._emit("zhaotu_escalate", {"npc_id": "npc_zhaotu", "stage": "violent_force", "text": config["zhaotu"]["stage_lines"]["violent_force"], "reason": "ambush_failed"}, player_id=None)
        return {
            "rule_text": f"你的偷袭被赵屠堪堪架开，他反手一拳砸得你气血翻涌。（气血 -20）{config['zhaotu']['stage_lines']['violent_force']}",
            "brief": "玩家偷袭失败，赵屠暴怒进入暴力报复。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": True,
            "debug": {"roll": roll, "chance": chance, "stage": "violent_force"},
        }

    def _act_fight_zhaotu(self, player_id, story, config, params, seed):
        if not self._zhaotu_alive():
            raise ValueError("赵屠已经不在了。")
        if self.combat_service is None:
            from app.modules.xiuxian.services.combat_service import CombatService

            self.combat_service = CombatService(self.repository, self.events)
        try:
            combat = self.combat_service.start(
                player_id,
                "npc_zhaotu",
                seed=seed,
                modifiers=self._combat_modifiers(player_id, story),
                witness=self._combat_witness(story, config),
                story_context=self.prompt_context(player_id, "npc_zhaotu"),
            )
        except Exception as error:  # noqa: BLE001
            raise ValueError(str(error)) from error
        if combat is None:
            raise KeyError("玩家不存在")
        return {
            "rule_text": "你抄起手边的东西，朝赵屠冲了过去。正面硬拼，你并不占上风。",
            "brief": "玩家与赵屠正面开战。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": False,
            "debug": {"combat": combat},
        }

    def _act_combat_attack(self, player_id, story, config, params, seed):
        return self._act_combat_action(player_id, story, config, {"move": "attack"}, seed)

    def _act_combat_defend(self, player_id, story, config, params, seed):
        return self._act_combat_action(player_id, story, config, {"move": "defend"}, seed)

    def _act_combat_flee(self, player_id, story, config, params, seed):
        return self._act_combat_action(player_id, story, config, {"move": "flee"}, seed)

    def _act_combat_action(self, player_id, story, config, params, seed):
        if self.combat_service is None:
            from app.modules.xiuxian.services.combat_service import CombatService

            self.combat_service = CombatService(self.repository, self.events)
        move = str(params.get("move", "attack"))
        try:
            result = self.combat_service.act(player_id, move)
        except Exception as error:  # noqa: BLE001
            raise ValueError(str(error)) from error
        if result is None:
            raise KeyError("玩家不存在")
        combat = result
        status = combat.get("status") if isinstance(combat, dict) else None
        texts: list[str] = []
        if status == "player_win":
            self._kill_zhaotu(player_id, story, "player", player_id, "正面战斗击杀赵屠")
            texts.append("赵屠晃了晃，重重栽倒在地。")
        elif status == "npc_win":
            self._set_ending(player_id, story, "dead", "你眼前一黑，倒在了赵屠的拳脚之下。")
            texts.append("你眼前一黑，倒了下去。")
        elif status == "fled":
            z = self._npc_data("npc_zhaotu")
            if z.get("stage") not in ("dead_or_retreat", "vendetta"):
                z["stage"] = "violent_force"
                z["violence_ticks"] = 0
                self._save_npc_data("npc_zhaotu", z)
            texts.append("你拼着挨了一下，从战团里脱出身来。")
        else:
            texts.append("拳脚相加，谁也没占到便宜。")
        return {
            "rule_text": "".join(texts),
            "brief": "战斗回合结算。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": False,
            "debug": {"combat": combat},
        }

    def _kill_zhaotu(self, player_id: str, story: dict, killer_type: str, killer_id: str, reason: str) -> None:
        npc = self.repository.get_npc("npc_zhaotu")
        if npc is not None and npc.status == "alive":
            npc.status = "dead"
            npc.died_tick = self._current_tick()
            npc.killer_type = killer_type
            npc.killer_id = killer_id
            self.repository.save_npc(npc)
            self._emit(
                "npc_death",
                {
                    "npc_id": npc.id,
                    "name": npc.name,
                    "killer_type": killer_type,
                    "killer_id": killer_id,
                    "died_tick": npc.died_tick,
                },
            )
        z = self._npc_data("npc_zhaotu")
        z["stage"] = "dead_or_retreat"
        z["violence_ticks"] = 0
        self._save_npc_data("npc_zhaotu", z)
        self._face_slap(player_id, story, 3, reason, f"赵屠倒下了，在场的人都看清了这一幕。（{reason}）")
        if killer_type != "player":
            self._set_flag(story, "zhaotu_dead_by_other", True)
        self._set_ending(player_id, story, "zhaotu_defeated", "赵屠倒下了，你保住了这个家。")
        # 石伯对赵屠之死的反应：被说服者包庇，其余人惊惧并留心神
        sh = self._npc_data("npc_shibo")
        stance = sh.get("stance", "neutral")
        if stance == "persuaded":
            text = "石伯上前一步，把众人的目光引开：「赵屠自己作孽，怨不得旁人。」"
            self._emit("shibo_stance", {"npc_id": "npc_shibo", "from": stance, "to": stance, "event": "cover_up", "text": text})
        else:
            sh["patrol_alert"] = True
            self._save_npc_data("npc_shibo", sh)
            text = "石伯脸色发白，攥着柴刀在村口来回张望，像是在等什么人。"
            self._emit("shibo_stance", {"npc_id": "npc_shibo", "from": stance, "to": stance, "event": "alert", "text": text})

    def _act_suwan_strike(self, player_id, story, config, params, seed):
        if not self._zhaotu_alive():
            raise ValueError("赵屠已经不在了。")
        s = self._npc_data("npc_suwan")
        if s.get("plan") not in ("feign_obey", "poison"):
            raise ValueError("苏晚还没准备好动手。")
        return self._resolve_suwan_strike(player_id, story, config, seed)

    def _resolve_suwan_strike(self, player_id, story, config, seed) -> dict:
        s = self._npc_data("npc_suwan")
        z = self._npc_data("npc_zhaotu")
        score = int(s.get("resolve", 40))
        if s.get("plan") == "poison":
            score += 20
        if not self._thugs_effective():
            score += 10
        else:
            score -= 15
        score -= 10
        roll = self._roll(seed, f"{player_id}:suwan_strike:{self._current_tick()}")
        if roll <= score:
            self._kill_zhaotu(player_id, story, "npc", "npc_suwan", "苏晚动手行刺")
            if s.get("plan") == "poison":
                self.repository.remove_npc_item(
                    "npc_suwan", "item_poison_herb", quantity=1, slot="carry"
                )
            s["resolve"] = _clamp(int(s.get("resolve", 40)) + 10)
            s["trust"] = _clamp(int(s.get("trust", 60)) + 10)
            s["plan"] = "none"
            self._save_npc_data("npc_suwan", s)
            self._emit("suwan_strike", {"npc_id": "npc_suwan", "success": True, "text": "苏晚袖中寒光一闪，赵屠捂住喉咙，难以置信地倒了下去。"}, player_id=None)
            return {
                "rule_text": "苏晚袖中短刃闪电般递出，赵屠捂着伤处倒下。（赵屠死于非玩家之手，三日内可尝试魂穿）",
                "brief": "苏晚动手成功，赵屠倒下。",
                "speaker_npc_id": "npc_suwan",
                "state_changed": True,
                "llm_narrate": True,
                "debug": {"roll": roll, "score": score},
            }
        z["suspicion_of_player"] = _clamp(int(z.get("suspicion_of_player", 10)) + 20)
        z["aggression"] = _clamp(int(z.get("aggression", 55)) + 20)
        z["stage"] = "violent_force"
        z["violence_ticks"] = 0
        self._save_npc_data("npc_zhaotu", z)
        s["fear"] = _clamp(int(s.get("fear", 70)) + 20)
        s["plan"] = "hide_scissors"
        self._save_npc_data("npc_suwan", s)
        self._emit("suwan_strike", {"npc_id": "npc_suwan", "success": False, "text": "苏晚刚摸到短刃就被赵大一把攥住手腕，赵屠脸色瞬间铁青。"}, player_id=None)
        return {
            "rule_text": "苏晚刚摸到短刃就被赵大攥住手腕。赵屠脸色铁青，彻底撕破了脸。" + config["zhaotu"]["stage_lines"]["violent_force"],
            "brief": "苏晚刺杀失败，赵屠暴怒。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": True,
            "debug": {"roll": roll, "score": score},
        }

    # ---- 残魂协作/背叛/逃跑/夺舍
    def _act_use_soul_coop(self, player_id, story, config, params, seed):
        threshold = int(config["soul"].get("sync_buff_threshold", 70))
        if int(story.get("soul_sync", 35)) < threshold:
            raise ValueError("残魂还在躁动，不肯全力配合你。")
        if self._flag(story, "soul_coop_active"):
            return {"ok": False, "rule_text": "残魂已经与你并肩，正等着一击。", "state_changed": False}
        story["soul_sync"] = _clamp(int(story.get("soul_sync", 35)) - 20)
        self._set_flag(story, "soul_coop_active", True)
        self._emit("soul_echo", {"player_id": player_id, "text": "残魂彻底与你并肩，所有记忆碎片同时涌上来。"}, player_id=player_id)
        return {
            "rule_text": "残魂彻底与你并肩，原主的执念和记忆同时涌上来——下一击将带着两个人的分量。",
            "brief": "玩家激发残魂完整协作。",
            "speaker_npc_id": "npc_suwan",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_hand_over_suwan(self, player_id, story, config, params, seed):
        s = self._npc_data("npc_suwan")
        s["trust"] = _clamp(int(s.get("trust", 60)) - 25)
        s["fear"] = _clamp(int(s.get("fear", 70)) + 15)
        s["suspicion"] = _clamp(int(s.get("suspicion", 20)) + 15)
        self._save_npc_data("npc_suwan", s)
        texts = self._soul_backlash(story, "hand_over_suwan")
        self._set_ending(player_id, story, "ruin", "赵屠带走了苏晚，也带走了这个家。")
        return {
            "rule_text": "你把手从苏晚腕上松开，赵大上前拽人。" + "".join(texts),
            "brief": "玩家交出苏晚，残魂反扑。",
            "speaker_npc_id": "npc_suwan",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_sell_house(self, player_id, story, config, params, seed):
        self._set_flag(story, "house_sold", True)
        texts = self._soul_backlash(story, "sell_house")
        self._set_ending(player_id, story, "ruin", "祖屋换了主人，陈家的根也断了。")
        return {
            "rule_text": "你在卖契上按了手印。" + "".join(texts),
            "brief": "玩家卖掉祖屋，残魂反扑。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_sign_indenture(self, player_id, story, config, params, seed):
        self._set_flag(story, "indentured", True)
        texts = self._soul_backlash(story, "sign_indenture")
        self._set_ending(player_id, story, "ruin", "你签下卖身契，连最后的退路也交了出去。")
        return {
            "rule_text": "你按了手印，把卖身契推给赵屠。" + "".join(texts),
            "brief": "玩家签下卖身契，残魂反扑。",
            "speaker_npc_id": "npc_zhaotu",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _flee_allowed(self, player_id, story) -> tuple[bool, str]:
        has_pass = self._has_item(player_id, "item_road_pass")
        sh = self._npc_data("npc_shibo")
        stance = sh.get("stance", "neutral")
        if has_pass:
            return True, ""
        if stance in ("sympathy", "persuaded") and not sh.get("patrol_alert"):
            return True, ""
        return False, "没有路引，村口不好过；先想办法让石伯松口。"

    def _act_flee_alone(self, player_id, story, config, params, seed):
        allowed, reason = self._flee_allowed(player_id, story)
        if not allowed:
            raise ValueError(reason)
        s = self._npc_data("npc_suwan")
        s["trust"] = _clamp(int(s.get("trust", 60)) - 20)
        s["fear"] = _clamp(int(s.get("fear", 70)) + 20)
        s["plan"] = "self_sacrifice" if int(s.get("trust", 60)) < 45 else "flee_with_player"
        self._save_npc_data("npc_suwan", s)
        self._emit("suwan_state", {"npc_id": "npc_suwan", "plan": s["plan"], "text": "苏晚看着你独自离开的方向，慢慢攥紧了袖子。"}, player_id=None)
        self._set_ending(player_id, story, "escape_alone", config["endings"]["escape_alone"]["summary"])
        return {
            "rule_text": "你趁夜色独自出了村口。身后，土屋方向传来苏晚压抑的哭声。",
            "brief": "玩家独自逃离新手村。",
            "speaker_npc_id": "npc_suwan",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_flee_with_suwan(self, player_id, story, config, params, seed):
        allowed, reason = self._flee_allowed(player_id, story)
        if not allowed:
            raise ValueError(reason)
        s = self._npc_data("npc_suwan")
        if int(s.get("trust", 60)) < 60 or s.get("plan") != "flee_with_player":
            raise ValueError("苏晚还没准备好跟你走，先取得她的信任并和她合计好。")
        if not self._has_item(player_id, "item_road_pass"):
            raise ValueError("带苏晚走需要路引。")
        self._set_ending(player_id, story, "escape_with_suwan", config["endings"]["escape_with_suwan"]["summary"])
        return {
            "rule_text": "你拉起苏晚的手，把路引塞进袖中，两人趁着夜色出了村口。",
            "brief": "玩家带苏晚成功逃离新手村。",
            "speaker_npc_id": "npc_suwan",
            "state_changed": True,
            "llm_narrate": True,
        }

    def _act_attempt_possess_zhaotu(self, player_id, story, config, params, seed):
        npc = self.repository.get_npc("npc_zhaotu")
        if npc is None or npc.status != "dead":
            raise ValueError("赵屠还活着。")
        if npc.killer_type == "player":
            raise ValueError("他是你亲手杀的，魂魄早已散了。")
        death_cfg = load_death()
        window = int(death_cfg["pool_days"]) * int(death_cfg["world_day_ticks"])
        if window > 0 and self._current_tick() - npc.died_tick > window:
            raise ValueError("三日期限已过，那具躯体已经进不去了。")
        if self.possession_service is None:
            from app.modules.xiuxian.services.possession_service import PossessionService

            self.possession_service = PossessionService(self.repository, self.events)
        try:
            entry = self.possession_service.enter(player_id, "npc_zhaotu", seed=seed)
        except Exception as error:  # noqa: BLE001
            raise ValueError(str(error)) from error
        if entry is None:
            raise KeyError("玩家不存在")
        self._set_flag(story, "possessed_host", "npc_zhaotu")
        detected = bool(entry.get("detected"))
        s = self._npc_data("npc_suwan")
        s["suspicion"] = _clamp(int(s.get("suspicion", 20)) + (20 if detected else 10))
        if detected:
            s["trust"] = _clamp(int(s.get("trust", 60)) - 10)
        self._save_npc_data("npc_suwan", s)
        thugs_alerted = detected
        self._set_flag(story, "thugs_alerted", thugs_alerted)
        self._emit(
            "thug_event",
            {
                "event": "possessed_detected" if detected else "possessed_unnoticed",
                "detected": detected,
                "text": (
                    "赵大赵二盯着「赵屠」的眼神变了：老大今天说话怎么像换了个人？"
                    if detected
                    else "赵大赵二没瞧出异样，只当赵屠今天转了性子。"
                ),
            },
            player_id=None,
        )
        self._set_ending(player_id, story, "possess_zhaotu", config["endings"]["possess_zhaotu"]["summary"])
        return {
            "rule_text": (
                "你压下翻涌的魂魄，钻进了赵屠的躯体。再睁眼时，赵大赵二正惊疑地盯着你，苏晚也悄悄退开了半步。（继承赵屠修为，但旧识起疑）"
                if detected
                else "你压下翻涌的魂魄，钻进了赵屠的躯体。赵大赵二没瞧出异样，可苏晚看你的眼神多了几分陌生。（继承赵屠修为，暂未被喽啰察觉）"
            ),
            "brief": (
                "玩家夺舍赵屠成功，获得其修为与势力，但被周围人察觉异常。"
                if detected
                else "玩家夺舍赵屠成功，获得其修为与势力，暂时瞒过了喽啰。"
            ),
            "speaker_npc_id": "npc_suwan",
            "state_changed": True,
            "llm_narrate": True,
            "debug": {"possession": entry, "detected": detected},
        }

    # ------------------------------------------------------------------ 叙事
    def _narrate(self, dto: StoryActionResultDTO, story: dict, config: dict) -> None:
        speaker_id = dto.speaker_npc_id or "npc_zhaotu"
        npc = self.repository.get_npc(speaker_id)
        if npc is None:
            dto.reply = dto.rule_text or FALLBACK_REPLY
            dto.source = "template"
            return
        relation = self.repository.get_relation(story["player_id"], speaker_id)
        context = self.prompt_context(story["player_id"], speaker_id, action_result=dto)
        worry = self.worry_for(speaker_id)
        brief = {"brief": dto.brief or dto.rule_text}
        recent = build_memory_lines(
            self.repository, story["player_id"], speaker_id, npc.name
        )
        if self.narrator is None:
            dto.reply = template_reply(
                npc, dto.rule_text, relation.value, brief, worry, story_context=context
            )
            dto.source = "template"
            return
        try:
            raw = self.narrator.reply(
                npc,
                f"（刚刚发生：{dto.rule_text}）",
                relation.value,
                recent,
                action_result=brief,
                worry=worry,
                story_context=context,
            )
        except Exception:  # noqa: BLE001
            dto.reply = template_reply(
                npc, dto.rule_text, relation.value, brief, worry, story_context=context
            )
            dto.source = "fallback"
            return
        filtered = sanitize(raw)
        if filtered == FALLBACK_REPLY:
            dto.reply = template_reply(
                npc, dto.rule_text, relation.value, brief, worry, story_context=context
            )
            dto.source = "fallback"
            return
        dto.reply = filtered or FALLBACK_REPLY
        source = getattr(self.narrator, "source", "llm")
        dto.source = "template" if source == "stub" else source

    @staticmethod
    def _ambient_hint(
        location: str,
        stage: str,
        patience: int,
        zhaotu_alive: bool,
        door_broken: bool = False,
    ) -> str:
        if location == "village_entrance":
            return "老槐树的影子被风吹得晃了晃。"
        if location == "butcher_shop":
            return "案板上的油光映着门口晃动的人影。"
        if not zhaotu_alive:
            return "屋里忽然静了下来。"
        if stage == "debt_collection":
            return "门外脚步来回踱着。" if patience >= 2 else "门外传来一声不耐的踹门声。"
        if stage == "humiliate_and_test":
            return "赵屠堵在门边，屋里酒气呛人。"
        if stage == "degrade_and_take":
            if door_broken:
                return "破木门歪在一边，赵屠在屋里等她答话。"
            return "苏晚的呼吸很轻，赵屠在等她答话。"
        if stage == "violent_force":
            if door_broken:
                return "赵屠在屋里按着刀柄，空气绷紧了。"
            return "刀鞘磕在门槛上，屋里的空气绷紧了。"
        if stage == "vendetta":
            return "赵屠捂着左肋，眼神阴沉。"
        return "屋里忽然静了下来。"

    # ------------------------------------------------------------------ 观测/线索
    def note_observe(self, player_id: str, npc_id: str) -> list[str]:
        """观察只记录已观察，不自动解锁底牌；底牌须由玩家主动试探/回忆输入触发。"""
        story = self._ensure_player(player_id)
        if story is None:
            return []
        return []

    def inspect_hints(self, player_id: str, npc_id: str) -> list[str]:
        story = self._ensure_player(player_id)
        if story is None:
            return []
        if npc_id == "npc_suwan":
            return ["她背抵着土墙，手一直藏在袖里。"]
        if npc_id == "npc_zhaotu":
            return ["他站得很稳，只有转身时左肩微微收着。"]
        if npc_id == "npc_shibo":
            return ["他按着旧柴刀，目光在村口与土屋之间来回。"]
        return []

    # ------------------------------------------------------------------ 可用行动
    def _available_actions(self, player_id: str, story: dict, config: dict) -> list[StoryActionOptionDTO]:
        actions: list[StoryActionOptionDTO] = []
        location = story.get("location", "home")
        z = self._npc_data("npc_zhaotu")
        s = self._npc_data("npc_suwan")
        sh = self._npc_data("npc_shibo")
        zhaotu_alive = self._zhaotu_alive()
        facts = set(story.get("known_facts") or [])

        def add(key, label, text="", target="", loc="", params=None):
            if params is None:
                if key == "search_house":
                    params = {"target": text or "room"}
                elif key == "pay_money":
                    params = {"amount": int(text or 10)}
                elif key in ("bribe_thug", "show_memory"):
                    params = {"target_npc_id": target}
                elif key == "move":
                    params = {"location": loc}
                elif key in ("combat_attack", "combat_defend", "combat_flee"):
                    params = {"move": text or "attack"}
                else:
                    params = {}
            actions.append(
                StoryActionOptionDTO(
                    key=key,
                    label=label,
                    text=text or label,
                    target_npc_id=target,
                    location=loc,
                    params=params,
                )
            )

        # 战斗中的行动优先展示
        if self.combat_service is not None:
            try:
                current = self.combat_service.current(player_id)
            except Exception:  # noqa: BLE001
                current = None
            if current and current.get("combat"):
                add("combat_attack", "出拳强攻", "attack")
                add("combat_defend", "架臂防守", "defend")
                add("combat_flee", "抽身逃跑", "flee")
                return actions

        if story.get("ending"):
            # 赵屠死于非玩家之手时，三日内仍可尝试魂穿（邪道结局）
            if story.get("ending") == "zhaotu_defeated" and self._flag(story, "zhaotu_dead_by_other"):
                add("attempt_possess_zhaotu", "尝试魂穿赵屠")
            return actions

        if location == "home":
            if not self._flag(story, "found_deed"):
                add("search_house", "翻灶台暗格", "stove")
            if not self._flag(story, "found_savings"):
                add("search_house", "翻旧木箱", "trunk")
            if not self._flag(story, "found_knife"):
                add("search_house", "找趁手的家伙", "room")
            if self._has_item(player_id, "item_land_deed") and not self._flag(story, "deed_hidden"):
                add("hide_deed", "把地契藏好")
            if zhaotu_alive:
                player = self.repository.get_player(player_id)
                stones = player.spirit_stones if player else 0
                debt = int(z.get("debt_remaining", 0))
                if debt > 0 and stones > 0:
                    amount = min(10, stones, debt)
                    add("pay_money", f"交出 {amount} 灵石", str(amount))
                add("refuse", "咬紧牙关，一文不给")
                add("protect_suwan", "挡在苏晚身前")
                add("scold_zhaotu", "喝骂赵屠")
                add("show_memory", "说起只有原主知道的事", target="npc_suwan")
                if z.get("stage") in ("humiliate_and_test", "degrade_and_take"):
                    add("accept_terms", "咬牙忍下条件")
                if z.get("stage") == "degrade_and_take":
                    add("kneel", "跪地求饶")
                if (
                    self._has_item(player_id, "item_kitchen_knife")
                    or "zhaotu_rib_wound" in facts
                    or int(story.get("soul_sync", 35)) >= 70
                ):
                    add("ambush_zhaotu", "偷袭赵屠")
                add("fight_zhaotu", "正面与赵屠拼命")
            if int(s.get("trust", 60)) >= 60 and int(s.get("suspicion", 20)) <= 40:
                add("collude_suwan", "与苏晚合计（假意顺从）", params={"plan": "feign_obey"})
                if self._has_item(player_id, "item_road_pass"):
                    add("collude_suwan", "与苏晚合计（一起逃）", params={"plan": "flee_with_player"})
            if s.get("plan") in ("feign_obey", "poison") and zhaotu_alive:
                add("suwan_strike", "示意苏晚动手")
            if self._has_item(player_id, "item_poison_herb"):
                add("prepare_poison", "把毒草交给苏晚")
            if int(story.get("soul_sync", 35)) >= 70 and not self._flag(story, "soul_coop_active"):
                add("use_soul_coop", "让残魂全力协作")
            if z.get("stage") in ("degrade_and_take", "violent_force") and zhaotu_alive:
                add("hand_over_suwan", "把苏晚交出去")
                add("sell_house", "按手印卖祖屋")
                add("sign_indenture", "签下卖身契")
        elif location == "village_entrance":
            if not self._flag(story, "gathered_poison"):
                add("gather_poison_herb", "在石缝里采毒草")
            add("ask_shibo", "向石伯求助")
            if sh.get("stance", "neutral") not in ("persuaded", "hostile"):
                add("pay_son_debt", "替石伯儿子还债（20 灵石）")
                add("bribe_shibo", "给石伯塞十块灵石")
            add("expose_zhaotu", "当众揭发赵屠")
            add("show_memory", "提起陈平父亲的旧事", target="npc_shibo")
            add("flee_alone", "独自离村")
            add("flee_with_suwan", "带苏晚离村")
        elif location == "butcher_shop":
            if zhaotu_alive:
                add("ambush_zhaotu", "在肉铺偷袭赵屠")
                add("fight_zhaotu", "在肉铺与赵屠拼命")
                add("expose_zhaotu", "当众揭发赵屠")
            add("bribe_thug", "收买赵大", target="npc_zhaoda")
            add("bribe_thug", "收买赵二", target="npc_zhaoer")
            add("provoke_thugs", "挑拨赵大赵二")
            if s.get("plan") in ("feign_obey", "poison") and zhaotu_alive:
                add("suwan_strike", "示意苏晚动手")
        if int(story.get("soul_sync", 35)) >= 70 and not self._flag(story, "soul_coop_active") and location != "home":
            add("use_soul_coop", "让残魂全力协作")
        # 地点切换
        for loc in config["locations"]:
            if loc["id"] != location:
                add("move", f"前往{loc['name']}", "", "", loc["id"])
        return actions

    # ------------------------------------------------------------------ 视图
    def view(self, player_id: str) -> StoryViewDTO | None:
        story = self._ensure_player(player_id)
        if story is None:
            return None
        config = self._config()
        z = self._npc_data("npc_zhaotu")
        s = self._npc_data("npc_suwan")
        sh = self._npc_data("npc_shibo")
        locations = config["locations"]
        loc_map = {loc["id"]: loc for loc in locations}
        loc_id = story.get("location", "home")
        loc = loc_map.get(loc_id, locations[0])

        # 离线回归摘要（基于事件表，不调用 LLM）
        offline_lines = self._offline_summary(player_id, story)

        # 在场人物（按地点 + 存活状态）
        alive_zhaotu = self._zhaotu_alive()
        actors: list[NpcBriefDTO] = []
        observed = self.repository.list_observed_npc_ids(player_id)
        for npc_id in self._present_npc_ids(story, config):
            npc = self.repository.get_npc(npc_id)
            if npc is None:
                continue
            relation = self.repository.get_relation(player_id, npc_id)
            if npc_id in observed:
                discovery = "observed"
            elif self.repository.list_dialogues(player_id, npc_id, limit=1):
                discovery = "met"
            else:
                discovery = "none"
            actors.append(
                NpcBriefDTO.from_model(
                    npc, relation, player_id=player_id,
                    has_shop=False, discovery=discovery,
                )
            )

        stage = z.get("stage", "debt_collection")
        patience = int(z.get("patience", 3))
        scene_for_hint = resolve_scene_state(self.repository, player_id, config)
        door_broken_view = bool(scene_for_hint["door_broken"])
        if alive_zhaotu:
            pressure_line = config["zhaotu"]["stage_lines"].get(stage, "")
            stage_label = config["zhaotu"]["stage_labels"].get(stage, "")
            if door_broken_view or scene_for_hint["zhaotu_zone"] == "inside":
                patience_line = "赵屠已经闯进屋里，再拖他就要拉人了。"
            else:
                patience_line = "他还能压着性子听你说话。" if patience >= 2 else "他的耐心快耗尽了。"
        else:
            stage = "dead_or_retreat"
            stage_label = config["zhaotu"]["stage_labels"].get(stage, "赵屠已死")
            pressure_line = "赵屠已经倒下，可事情还没完。"
            patience_line = ""
        possess_window = bool(
            story.get("ending") == "zhaotu_defeated"
            and self._flag(story, "zhaotu_dead_by_other")
        )
        if door_broken_view or scene_for_hint["zhaotu_zone"] == "inside":
            scene_scope = "屋里"
        elif loc_id == "home" and alive_zhaotu:
            scene_scope = "门外"
        else:
            scene_scope = scene_for_hint["location"]
        dilemma = StoryDilemmaDTO(
            stage=stage,
            stage_label=stage_label,
            pressure_line=pressure_line,
            patience_line=patience_line,
            hint=self._ambient_hint(
                loc_id, stage, patience, alive_zhaotu, door_broken=door_broken_view
            ),
            window_open=bool(not story.get("ending")) or possess_window,
            scene_scope=scene_scope,
        )

        sync = int(story.get("soul_sync", 35))
        hostility = int(story.get("soul_hostility", 0))
        if hostility >= 40:
            soul = StorySoulDTO(state_label="残魂反噬", hint="原主的残魂在体内冲撞，随时可能夺走你的声音。", sync_band="乱")
        elif sync >= 70:
            soul = StorySoulDTO(state_label="残魂并肩", hint="原主的执念与你同向，记忆与直觉都清晰起来。", sync_band="高")
        elif sync >= 45:
            soul = StorySoulDTO(state_label="残魂低语", hint="偶尔有陌生的记忆碎片闪过。", sync_band="中")
        else:
            soul = StorySoulDTO(state_label="残魂躁动", hint="原主的残魂还在提防你。", sync_band="低")

        fact_map = {fact["key"]: fact["label"] for fact in config["facts"]}
        known_facts = [
            StoryFactDTO(key=key, label=fact_map.get(key, key))
            for key in (story.get("known_facts") or [])
        ]

        ending = None
        if story.get("ending"):
            info = config["endings"].get(story["ending"], {})
            ending = StoryEndingDTO(
                key=story["ending"],
                title=info.get("title", story["ending"]),
                summary=info.get("summary", ""),
            )

        ego = self._ego_profile(player_id)
        beats = self._render_opening_beats(config, ego)
        combat_view = None
        if self.combat_service is not None:
            try:
                current = self.combat_service.current(player_id)
                combat_view = current.get("combat") if current else None
            except Exception:  # noqa: BLE001
                combat_view = None

        return StoryViewDTO(
            player_id=player_id,
            scenario_version=story.get("scenario_version", "v3"),
            opening={"seen": bool(story.get("opening_seen")), "beats": [b.model_dump() for b in beats]},
            location=StoryLocationDTO(id=loc["id"], name=loc["name"], description=loc.get("description", "")),
            locations=[StoryLocationDTO(id=item["id"], name=item["name"], description=item.get("description", "")) for item in locations],
            actors=actors,
            dilemma=dilemma,
            soul=soul,
            known_facts=known_facts,
            available_actions=self._available_actions(player_id, story, config),
            ending=ending,
            offline_summary=offline_lines,
            combat=combat_view,
            debug={
                "location": loc_id,
                "stage": stage,
                "aggression": z.get("aggression"),
                "patience": z.get("patience"),
                "suspicion_of_player": z.get("suspicion_of_player"),
                "debt_remaining": z.get("debt_remaining"),
                "suwan": {"trust": s.get("trust"), "fear": s.get("fear"), "suspicion": s.get("suspicion"), "resolve": s.get("resolve"), "plan": s.get("plan")},
                "shibo": {"stance": sh.get("stance"), "patrol_alert": sh.get("patrol_alert")},
                "soul": {"sync": sync, "hostility": hostility, "deviation": story.get("deviation", 0)},
                "ego": {
                    "ego_name": ego.get("ego_name"),
                    "past_life": ego.get("past_life"),
                    "profession_key": profession_for(ego).get("key"),
                },
                "flags": story.get("flags", {}),
            },
        )

    def _offline_summary(self, player_id: str, story: dict) -> list[str]:
        since = int(story.get("last_seen_event_id", 0) or 0)
        latest = self.repository.latest_event_id() or 0
        if latest <= since:
            return []
        events = self.repository.list_events(since=since, limit=100, player_id=player_id)
        lines: list[str] = []
        labels = {
            "zhaotu_escalate": "赵屠的逼迫升级了",
            "face_slap": "有人当场折了赵屠的面子",
            "shibo_stance": "石伯的立场有了变化",
            "suwan_state": "苏晚那边有了动静",
            "suwan_strike": "苏晚动过手",
            "story_ending": "事情有了结果",
            "thug_event": "赵大赵二那边起了动静",
        }
        for event in events:
            if event.type not in labels or not labels[event.type]:
                continue
            payload = event.payload or {}
            text = str(payload.get("text") or "").strip()
            if not text:
                text = labels[event.type]
            if text not in lines:
                lines.append(text)
        story["last_seen_event_id"] = latest
        self._save_story(story)
        return lines[-5:]

    # ------------------------------------------------------------------ 世界节拍/离线推演
    def advance_tick(self, tick_seq: int) -> list:
        config = self._config()
        changed = []
        z = self._npc_data("npc_zhaotu")
        if self._zhaotu_alive():
            stage = z.get("stage", "debt_collection")
            if stage in ("debt_collection", "humiliate_and_test", "degrade_and_take"):
                patience = int(z.get("patience", 3))
                if patience > 1:
                    z["patience"] = patience - 1
                    if z["patience"] == 1:
                        warning_text = self._pressure_text(
                            config, "door_pressure", 3,
                            "赵屠的耐心只剩最后一分了，再没有动作他就要变本加厉。",
                        )
                        event = self._emit_pressure_warning(
                            {
                                "npc_id": "npc_zhaotu",
                                "stage": stage,
                                "text": warning_text,
                                "tick_seq": tick_seq,
                            },
                        )
                        if event is not None:
                            changed.append(event)
                else:
                    esc = config["zhaotu"]["yield_escalation"].get(stage)
                    if esc:
                        new_stage, aggression_add, suspicion_add = esc
                        text, event = self._apply_zhaotu_stage(
                            None,
                            z,
                            config,
                            new_stage,
                            "patience_expired",
                            aggression_add=aggression_add,
                            suspicion_add=suspicion_add,
                            tick_seq=tick_seq,
                        )
                        changed.append(event)
                        if new_stage == "violent_force":
                            s_violence = self._npc_data("npc_suwan")
                            s_violence["fear"] = _clamp(int(s_violence.get("fear", 70)) + 10)
                            self._save_npc_data("npc_suwan", s_violence)
                            reacted = self._shibo_react_to_violence(tick_seq)
                            if reacted is not None:
                                changed.append(reacted)
                self._save_npc_data("npc_zhaotu", z)
            elif stage == "violent_force":
                limit = int(config["offline"].get("violent_force_capture_ticks", 4))
                if not self._get_world_flag("home_taken"):
                    z["violence_ticks"] = int(z.get("violence_ticks", 0)) + 1
                    if z["violence_ticks"] >= limit:
                        self._set_flag_state("home_taken", True)
                        s = self._npc_data("npc_suwan")
                        if s.get("plan") in ("hide_scissors", "poison", "feign_obey") and int(s.get("resolve", 40)) >= 50:
                            self._set_flag_state("suwan_status", "fled")
                            text = "赵屠带人占了土屋，苏晚趁乱从后窗逃进了山里。"
                        else:
                            self._set_flag_state("suwan_status", "captured")
                            text = "赵屠带人占了土屋，苏晚被赵大赵二拖出了门。"
                        event = self._emit(
                            "zhaotu_escalate",
                            {
                                "npc_id": "npc_zhaotu",
                                "stage": "violent_force",
                                "stage_label": config["zhaotu"]["stage_labels"].get("violent_force", ""),
                                "text": text,
                                "reason": "offline_capture",
                                "tick_seq": tick_seq,
                            },
                        )
                        changed.append(event)
                        z["violence_ticks"] = 0
                self._save_npc_data("npc_zhaotu", z)

        # 苏晚计划随状态自发演化
        s = self._npc_data("npc_suwan")
        if s.get("plan") not in ("flee_with_player", "poison", "self_sacrifice"):
            plan_texts = self._update_suwan_plan(s, z, None)
            if plan_texts:
                self._save_npc_data("npc_suwan", s)
                event = self._emit(
                    "suwan_state",
                    {"npc_id": "npc_suwan", "plan": s.get("plan"), "text": plan_texts[0], "tick_seq": tick_seq},
                )
                changed.append(event)
            # 假意顺从/下毒者等待时机：连续若干拍后自动动手
            if s.get("plan") in ("feign_obey", "poison") and self._zhaotu_alive():
                s["plan_ticks"] = int(s.get("plan_ticks", 0)) + 1
                self._save_npc_data("npc_suwan", s)
                if s["plan_ticks"] >= int(config["offline"].get("plan_ticks_for_strike", 2)):
                    story_players = self._all_player_stories()
                    seed_base = tick_seq
                    for story in story_players:
                        if not self._zhaotu_alive():
                            break
                        result = self._resolve_suwan_strike(story["player_id"], story, config, seed=seed_base)
                        story["last_action_tick"] = tick_seq
                        self._save_story(story)
                        changed.append(result.get("debug", {}))

        # 残魂偏离检定
        for story in self._all_player_stories():
            if story.get("ending"):
                continue
            deviation = int(story.get("deviation", 0))
            threshold = int(config["soul"].get("deviation_threshold", 60))
            if deviation >= threshold and int(story.get("last_action_tick", 0)) + 3 <= tick_seq:
                self._soul_backlash(story, "deviation")
                story["deviation"] = 0
                self._save_story(story)
        return changed

    def _shibo_react_to_violence(self, tick_seq: int):
        """赵屠撕破脸时石伯的公开反应（同一世界只提示一次）。"""
        if self._get_world_flag("shibo_warned"):
            return None
        self._set_flag_state("shibo_warned", True)
        sh = self._npc_data("npc_shibo")
        before = sh.get("stance", "neutral")
        if before == "neutral":
            sh["stance"] = "fear"
            self._save_npc_data("npc_shibo", sh)
        text = "石伯在村口来回踱步，按着柴刀的手紧了又紧，终究没有迈出那一步。"
        self._emit(
            "shibo_stance",
            {
                "npc_id": "npc_shibo",
                "from": before,
                "to": sh.get("stance", before),
                "text": text,
                "tick_seq": tick_seq,
            },
        )
        return "shibo_stance"

    def _set_flag_state(self, key: str, value) -> None:
        """世界级 flag 存于 story_npcs world_flags 行。"""
        data = self.repository.get_story_npc("__world__") or {}
        data[key] = value
        self.repository.save_story_npc("__world__", data)

    def _get_world_flag(self, key: str, default=None):
        data = self.repository.get_story_npc("__world__") or {}
        return data.get(key, default)

    def _all_player_stories(self) -> list[dict]:
        stories = []
        for player in self.repository.list_players():
            story = self._ensure_player(player.id)
            if story is not None:
                stories.append(story)
        return stories
