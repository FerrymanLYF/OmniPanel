"""对话编排服务：规则算关系值与挂念结算，LLM 只做叙事，状态由代码写入。

边界（docs/真实修仙ol.md §6）：
- 读取玩家/NPC/关系/最近 5 条对话/当前挂念后交给叙事器；
- 叙事器返回文本必须经 sanitize 过滤状态指令与超长内容；
- relation_delta 由关键词规则与挂念赠予规则计算，叙事器不参与数值决策；
- 玩家递物品由 talk_intent 确定性识别，WorryService 规则结算（扣物品/加关系/挂念流转）；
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
from app.modules.xiuxian.services.talk_intent import match_give_item

logger = logging.getLogger("app.xiuxian.talk")

RECENT_DIALOGUE_LIMIT = 5


class TalkError(ValueError):
    """对话规则违规（如对方已故），由控制器转 400。"""


class TalkService:
    """对话领域服务：编排叙事与规则，所有持久化经仓储完成。"""

    def __init__(
        self,
        repository: XiuxianRepository,
        narrator: Narrator,
        events=None,
        worry_service=None,
    ) -> None:
        self.repository = repository
        self.narrator = narrator
        self.relation_service = RelationService(repository)
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events
        if worry_service is None:
            from app.modules.xiuxian.services.worry_service import WorryService

            worry_service = WorryService(repository, events)
            worry_service.sync_content()
        self.worry_service = worry_service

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
        worry = self.worry_service.current(npc_id)

        keyword_delta = compute_relation_delta(message)
        give = match_give_item(npc_id, message)
        action_result: ActionResultDTO | None = None
        relation_applied_by_rule = False
        delta = keyword_delta

        if give is not None:
            settlement = self.worry_service.handle_gift(
                player_id, npc_id, give.item_id, extra_delta=keyword_delta
            )
            if settlement.get("applied"):
                delta = int(settlement.get("relation_delta", 0) or 0)
                relation_applied_by_rule = True
            action_result = ActionResultDTO(
                intent="give_item",
                label=f"递{give.item_name}",
                relation_delta=int(settlement.get("relation_delta", 0) or 0),
                worry_key=str(settlement.get("worry_to", "") or ""),
                text=str(settlement.get("text", "") or ""),
                brief=str(settlement.get("brief", "") or ""),
            )

        effective_relation = clamp_value(relation.value + delta)
        reply, source = self._generate_reply(
            npc,
            message,
            effective_relation,
            recent_lines,
            action_result=action_result,
            worry=worry,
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
            if not relation_applied_by_rule and delta != 0:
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

    def _generate_reply(
        self,
        npc,
        message: str,
        relation_value: int,
        recent_lines: list[str],
        action_result: ActionResultDTO | None = None,
        worry: dict | None = None,
    ) -> tuple[str, str]:
        """调用叙事器并过滤，返回 (reply, source)。

        任何异常或疑似状态指令都回退规则模板（source=fallback），绝不落库 LLM 原始输出。
        """
        try:
            raw = self.narrator.reply(
                npc,
                message,
                relation_value,
                recent_lines,
                action_result=action_result,
                worry=worry,
            )
        except Exception:
            return (
                template_reply(npc, message, relation_value, action_result, worry),
                "fallback",
            )
        filtered = sanitize(raw)
        if filtered == FALLBACK_REPLY:
            return (
                template_reply(npc, message, relation_value, action_result, worry),
                "fallback",
            )
        return filtered, getattr(self.narrator, "source", "llm")
