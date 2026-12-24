"""对话编排服务：V3 行动走 StoryService 规则结算，普通对话由 LLM 叙事，状态由代码写入。

边界（docs/真实修仙ol.md §6 / 新手村剧情-V3.0 §9）：
- 自由输入先由 talk_intent 确定性映射 action_key，命中即交给 StoryService 规则结算；
- 未命中走普通对话：LLM 只生成台词，关系值由关键词规则计算，状态由代码写入；
- 叙事器输出必须经 sanitize 过滤；
- source 口径：llm=真实 LLM，template=规则模板/Stub，rule=纯规则动作无 LLM，fallback=LLM 异常/被过滤。
"""

from __future__ import annotations

import logging

from app.modules.xiuxian.dto.xiuxian_dto import ActionResultDTO, TalkResultDTO
from app.modules.xiuxian.models.xiuxian import Dialogue
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.dialogue_context import build_dialogue_context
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
from app.modules.xiuxian.services.talk_intent import is_identity_doubt, match_story_action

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
        story_service=None,
    ) -> None:
        self.repository = repository
        self.narrator = narrator
        self.relation_service = RelationService(repository)
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events
        self.story_service = story_service

    def talk(self, player_id: str, npc_id: str, message: str) -> TalkResultDTO | None:
        """执行一次对话；玩家或 NPC 不存在时返回 None，由控制器转 404。"""
        player = self.repository.get_player(player_id)
        if player is None:
            return None
        npc = self.repository.get_npc(npc_id)
        if npc is None:
            return None
        if npc.status != "alive":
            raise TalkError("对方已经不在了")

        # 1) V3 剧情行动路由：命中则规则先结算，再由 StoryService 交给 LLM 写台词
        if self.story_service is not None:
            matched = match_story_action(npc_id, message)
            if matched is not None:
                action, params = matched
                result = self.story_service.apply_action(player_id, action, params)
                reply = result.reply or result.rule_text or "……"
                summary = summarize_turn(message, reply)
                action_result = ActionResultDTO(
                    intent=result.intent or action,
                    label=result.label,
                    relation_delta=result.relation_delta,
                    worry_key="",
                    text=result.rule_text,
                    brief=result.brief,
                )
                with self.repository.transaction():
                    self.repository.add_dialogue(
                        Dialogue(
                            player_id=player_id,
                            npc_id=npc_id,
                            player_msg=message,
                            npc_reply=reply,
                        )
                    )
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
                            "relation_delta": result.relation_delta,
                            "intent": result.intent or action,
                        },
                        player_id=player_id,
                    )
                logger.info(
                    "stage=talk source=%s npc_id=%s intent=%s",
                    result.source, npc_id, result.intent or action,
                )
                return TalkResultDTO(
                    reply=reply,
                    state_changed=result.state_changed or result.relation_delta != 0,
                    relation_delta=result.relation_delta,
                    memory_summary=summary,
                    source=result.source,
                    intent=result.intent or action,
                    action_result=action_result,
                    scene_text=result.scene_text,
                )

        # 2) 普通自由对话（先结算「不像原主」的规则后果，再让 LLM 依结果叙事）
        relation = self.repository.get_relation(player_id, npc_id)
        recent_lines = build_memory_lines(self.repository, player_id, npc_id, npc.name)
        worry = self.story_service.main_worry(npc_id) if self.story_service else None
        identity_result = None
        if self.story_service is not None and is_identity_doubt(message):
            try:
                identity_result = self.story_service.apply_identity_doubt(
                    player_id, npc_id, message
                )
            except Exception:  # noqa: BLE001 - 身份质疑后果失败不阻断对话
                identity_result = None
        story_context = build_dialogue_context(
            self.repository,
            player_id,
            npc_id,
            story_service=self.story_service,
            action_result=identity_result,
        )
        delta = compute_relation_delta(message)
        effective_relation = clamp_value(relation.value + delta)
        reply, source = self._generate_reply(
            npc,
            message,
            effective_relation,
            recent_lines,
            action_result=identity_result,
            worry=worry,
            story_context=story_context,
        )
        logger.info(
            "stage=talk source=%s npc_id=%s intent=%s",
            source, npc_id, identity_result.intent if identity_result else "",
        )
        summary = summarize_turn(message, reply)
        with self.repository.transaction():
            self.repository.add_dialogue(
                Dialogue(
                    player_id=player_id,
                    npc_id=npc_id,
                    player_msg=message,
                    npc_reply=reply,
                )
            )
            if delta != 0:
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
                    "intent": "",
                },
                player_id=player_id,
            )
        scene_text = ""
        if self.story_service is not None:
            try:
                scene_text = self.story_service.apply_delay_pressure(player_id, npc_id, message) or ""
            except Exception:  # noqa: BLE001 - 剧情压迫失败不影响对话返回
                logger.warning("stage=talk delay_pressure error", exc_info=True)
        return TalkResultDTO(
            reply=reply,
            state_changed=delta != 0 or bool(scene_text) or identity_result is not None,
            relation_delta=delta,
            memory_summary=summary,
            source=source,
            intent=identity_result.intent if identity_result else "",
            scene_text=scene_text,
            action_result=identity_result,
        )

    def list_dialogues(
        self, player_id: str, npc_id: str, limit: int = RECENT_DIALOGUE_LIMIT
    ) -> list[Dialogue] | None:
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
        story_context: dict | None = None,
    ) -> tuple[str, str]:
        try:
            try:
                raw = self.narrator.reply(
                    npc,
                    message,
                    relation_value,
                    recent_lines,
                    action_result=action_result,
                    worry=worry,
                    story_context=story_context,
                )
            except TypeError:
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
                template_reply(
                    npc, message, relation_value, action_result, worry, story_context=story_context
                ),
                "fallback",
            )
        filtered = sanitize(raw)
        if filtered == FALLBACK_REPLY:
            return (
                template_reply(
                    npc, message, relation_value, action_result, worry, story_context=story_context
                ),
                "fallback",
            )
        source = getattr(self.narrator, "source", "llm")
        if source == "stub":
            source = "template"
        return filtered, source
