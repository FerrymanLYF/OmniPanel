"""对话编排服务：规则算关系值与意图进度，LLM 只做叙事，状态由代码写入。

边界（docs/真实修仙ol.md §6）：
- 读取玩家/NPC/关系/最近 5 条对话后交给叙事器；
- 叙事器返回文本必须经 sanitize 过滤状态指令与超长内容；
- relation_delta 由关键词规则与意图规则计算，叙事器不参与数值决策；
- 对话意图由 talk_intent 确定性规则识别，任务进度与奖励由 QuestService 结算，
  LLM 只收到规则结算事实并把它写成台词；
- 异常/超时统一回退规则模板（source=fallback），不解析 LLM 输出中的结构化指令。
"""

from __future__ import annotations

import logging

from app.modules.xiuxian.dto.xiuxian_dto import ActionResultDTO, TalkResultDTO
from app.modules.xiuxian.models.xiuxian import Dialogue
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.llm_narrator import (
    FALLBACK_REPLY,
    Narrator,
    sanitize,
    template_reply,
)
from app.modules.xiuxian.services.memory_service import (
    build_memory_lines,
    merge_memory_summary,
    summarize_turn,
)
from app.modules.xiuxian.services.relation_service import (
    RelationService,
    clamp_value,
    compute_relation_delta,
)
from app.modules.xiuxian.services.talk_intent import TalkIntent, match_talk_intent

logger = logging.getLogger("app.xiuxian.talk")

RECENT_DIALOGUE_LIMIT = 5
INTENT_FEEDBACK_PREFIX = {
    "help_liuniang_weigh_herbs": "三斤二两记下，柳娘点头",
}


def _signed(value: int) -> str:
    return f"+{value}" if value > 0 else str(value)


class TalkError(ValueError):
    """对话规则违规（如对方已故），由控制器转 400。"""


class TalkService:
    """对话领域服务：编排叙事与规则，所有持久化经仓储完成。"""

    def __init__(
        self,
        repository: XiuxianRepository,
        narrator: Narrator,
        events=None,
        quest_service=None,
    ) -> None:
        self.repository = repository
        self.narrator = narrator
        self.relation_service = RelationService(repository)
        self.quest_service = quest_service
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    def talk(self, player_id: str, npc_id: str, message: str) -> TalkResultDTO | None:
        """执行一次对话；玩家或 NPC 不存在时返回 None，由控制器转 404。"""
        player = self.repository.get_player(player_id)
        if player is None:
            return None
        npc = self.repository.get_npc(npc_id)
        if npc is None:
            return None
        # 死亡状态是世界共享事实：任一玩家击杀后，其他玩家也不能再对话
        if npc.status != "alive":
            raise TalkError("对方已经不在了")

        relation = self.repository.get_relation(player_id, npc_id)
        recent_lines = build_memory_lines(
            self.repository, player_id, npc_id, npc.name
        )

        keyword_delta = compute_relation_delta(message)
        intent = match_talk_intent(npc_id, message)
        action_result: ActionResultDTO | None = None
        intent_delta = 0
        if intent is not None and self.quest_service is not None:
            action_result = self._settle_intent(
                player_id, npc_id, intent, keyword_delta
            )
            if action_result is not None:
                intent_delta = intent.relation_bonus

        delta = keyword_delta + intent_delta
        effective_relation = clamp_value(relation.value + delta)
        reply, source = self._generate_reply(
            npc, message, effective_relation, recent_lines, action_result
        )
        logger.info(
            "stage=talk source=%s npc_id=%s intent=%s",
            source,
            npc_id,
            action_result.intent if action_result else "",
        )
        summary = summarize_turn(message, reply)

        # 写阶段统一进事务；NPC 记忆在事务内重读后合并，避免并发对话互相覆盖摘要
        with self.repository.transaction():
            self.repository.add_dialogue(
                Dialogue(
                    player_id=player_id,
                    npc_id=npc_id,
                    player_msg=message,
                    npc_reply=reply,
                )
            )
            self.relation_service.apply_delta(player_id, npc_id, delta)

            latest_npc = self.repository.get_npc(npc_id)
            if latest_npc is not None:
                latest_npc.last_dialogue = merge_memory_summary(
                    latest_npc.last_dialogue, player_id, summary
                )
                self.repository.save_npc(latest_npc)

            self.events.emit(
                "talk",
                {
                    "player_id": player_id,
                    "npc_id": npc_id,
                    "relation_delta": delta,
                    "intent": action_result.intent if action_result else "",
                },
                player_id=player_id,
            )

        return TalkResultDTO(
            reply=reply,
            state_changed=delta != 0,
            relation_delta=delta,
            memory_summary=summary,
            source=source,
            intent=action_result.intent if action_result else "",
            action_result=action_result,
        )

    def list_dialogues(
        self, player_id: str, npc_id: str, limit: int = RECENT_DIALOGUE_LIMIT
    ) -> list[Dialogue] | None:
        """读取对话历史（按时间正序），供前端刷新后仍能复原；玩家/NPC 不存在返回 None。"""
        if self.repository.get_player(player_id) is None:
            return None
        if self.repository.get_npc(npc_id) is None:
            return None
        return self.repository.list_dialogues(player_id, npc_id, limit=limit)

    # ------------------------------------------------------------------ 意图结算
    def _settle_intent(
        self,
        player_id: str,
        npc_id: str,
        intent: TalkIntent,
        keyword_delta: int,
    ) -> ActionResultDTO | None:
        """规则层结算对话意图：自动接取 → 写 talk_action 事件推进进度 → 满进度自动交付。

        任何任务规则异常都只记日志并按「未触发」处理，保证对话不中断。
        """
        try:
            current = self._quest_entry(player_id, intent.quest_id)
            if current is None:
                return None
            status = current.get("status")
            if status in ("completed", "failed"):
                return None
            if status == "available":
                self.quest_service.accept(player_id, intent.quest_id)
                current = self._quest_entry(player_id, intent.quest_id)
                if current is None or current.get("status") != "active":
                    return None
            if int(current.get("progress", 0)) >= int(current.get("target", 1)):
                return None

            self.events.emit(
                "talk_action",
                {"player_id": player_id, "npc_id": npc_id, "action": intent.id},
                player_id=player_id,
            )
            updated = self._quest_entry(player_id, intent.quest_id) or current
            progress = int(updated.get("progress", 0))
            target = int(updated.get("target", 1))
            completed = False
            rewards: dict = {}
            reward_relation_delta = 0

            if progress >= target:
                report = self.quest_service.report(player_id, intent.quest_id)
                if report:
                    completed = True
                    rewards = report.get("rewards", {}) or {}
                    quest_rewards = updated.get("rewards") or {}
                    relation_reward = quest_rewards.get("relation") or {}
                    reward_relation_delta = int(relation_reward.get("delta", 0) or 0)
                refreshed = self._quest_entry(player_id, intent.quest_id)
                if refreshed is not None:
                    updated = refreshed
                    progress = int(updated.get("progress", progress))
                    target = int(updated.get("target", target))

            total_relation = (
                keyword_delta + intent.relation_bonus + reward_relation_delta
            )
            return ActionResultDTO(
                intent=intent.id,
                label=intent.label,
                quest_id=intent.quest_id,
                quest_name=str(updated.get("name") or intent.label),
                progress=progress,
                target=target,
                completed=completed,
                relation_delta=total_relation,
                rewards=rewards,
                text=self._feedback_text(
                    intent,
                    str(updated.get("name") or intent.label),
                    progress,
                    target,
                    completed,
                    total_relation,
                    rewards,
                ),
                brief=self._action_brief(
                    intent, progress, target, completed, total_relation
                ),
            )
        except Exception as error:  # noqa: BLE001 - 任务规则异常不阻断对话
            logger.warning(
                "stage=talk intent_settle_failed intent=%s error=%s",
                intent.id,
                error,
            )
            return None

    def _quest_entry(self, player_id: str, quest_id: str) -> dict | None:
        if self.quest_service is None:
            return None
        for item in self.quest_service.entries(player_id):
            if item.get("quest_id") == quest_id:
                return item
        return None

    def _feedback_text(
        self,
        intent: TalkIntent,
        quest_name: str,
        progress: int,
        target: int,
        completed: bool,
        total_relation: int,
        rewards: dict,
    ) -> str:
        prefix = INTENT_FEEDBACK_PREFIX.get(intent.id, intent.label)
        if completed:
            progress_text = f"任务「{quest_name}」完成"
        else:
            progress_text = f"任务「{quest_name}」进度 {progress}/{target}"
        sentence = f"{prefix}。"
        if total_relation:
            sentence += f"关系 {_signed(total_relation)}，"
        sentence += progress_text
        if completed:
            reward_text = self._reward_text(rewards)
            if reward_text:
                sentence += f"，获得{reward_text}"
        return sentence + "。"

    def _reward_text(self, rewards: dict) -> str:
        parts: list[str] = []
        stones = int(rewards.get("spirit_stones", 0) or 0)
        if stones:
            parts.append(f"灵石 ×{stones}")
        for row in rewards.get("items", []) or []:
            item_id = str(row.get("item_id", ""))
            quantity = int(row.get("quantity", 1))
            item = self.repository.get_item(item_id) if item_id else None
            name = item.name if item is not None else item_id
            parts.append(f"{name} ×{quantity}")
        return "、".join(parts)

    @staticmethod
    def _action_brief(
        intent: TalkIntent,
        progress: int,
        target: int,
        completed: bool,
        total_relation: int,
    ) -> str:
        relation_text = f"，关系 {_signed(total_relation)}" if total_relation else ""
        outcome = "任务完成并已发放奖励" if completed else "继续"
        return (
            f"玩家应下帮你称药，任务「{intent.label}」进度 {progress}/{target}"
            f"{relation_text}，{outcome}。"
        )

    def _generate_reply(
        self,
        npc,
        message: str,
        relation_value: int,
        recent_lines: list[str],
        action_result: ActionResultDTO | None = None,
    ) -> tuple[str, str]:
        """调用叙事器并过滤，返回 (reply, source)。

        任何异常或疑似状态指令都回退规则模板（source=fallback），绝不落库 LLM 原始输出。
        """
        try:
            if action_result is None:
                raw = self.narrator.reply(npc, message, relation_value, recent_lines)
            else:
                raw = self.narrator.reply(
                    npc,
                    message,
                    relation_value,
                    recent_lines,
                    action_result=action_result,
                )
        except Exception:
            return (
                template_reply(npc, message, relation_value, action_result),
                "fallback",
            )
        filtered = sanitize(raw)
        if filtered == FALLBACK_REPLY:
            return (
                template_reply(npc, message, relation_value, action_result),
                "fallback",
            )
        return filtered, getattr(self.narrator, "source", "llm")
