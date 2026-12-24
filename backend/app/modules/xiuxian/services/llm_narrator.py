"""LLM 叙事层：只读状态 -> 纯文本回复。

边界（docs/真实修仙ol.md §6）：
- LLM 只负责把世界状态翻译成 NPC 的话，禁止输出/解析任何状态变更指令；
- 关系值等数值由领域规则计算，不由叙事层决定；
- 默认使用确定性 StubNarrator，配置真实 provider 时替换实现即可。
"""

from __future__ import annotations

import re
from typing import Protocol

from app.modules.xiuxian.models.xiuxian import Npc

FALLBACK_REPLY = "……对方沉默了片刻，没有接话。"
STATE_CHANGE_PATTERNS = (
    r"移动到",
    r"你的修为",
    r"境界(提升|突破)",
    r"生命值?[+-＋]\d*",
    r"(?:气血|灵石|修为)\s*[+\-＋-]\s*\d+",
    # V3 越权状态表述：属性/好感/同步数值变化与夺舍结果只能由代码宣布
    r"属性\s*[+\-＋]",
    r"好感度?\s*[+\-＋]\s*\d+",
    r"同步(?:值|度)?\s*[+\-＋]\s*\d+",
    r"阶段(提升|升级|推进)",
    r"夺舍成功",
    r"转化(?:成功|失败)",
    r"\{.*\}",
)
MAX_REPLY_LENGTH = 120


class Narrator(Protocol):
    def reply(
        self,
        npc: Npc,
        message: str,
        relation_value: int = 50,
        recent: list[str] | None = None,
        action_result=None,
        worry=None,
        story_context: dict | None = None,
    ) -> str: ...


def attitude_label(value: int) -> str:
    if value >= 70:
        return "友善"
    if value <= 30:
        return "冷漠"
    return "陌生"


def _action_brief(action_result) -> str:
    if action_result is None:
        return ""
    if isinstance(action_result, dict):
        return str(action_result.get("brief") or "")
    return str(getattr(action_result, "brief", "") or "")


def _profile_lines(npc: Npc) -> str:
    profile = getattr(npc, "profile", None) or {}
    if not isinstance(profile, dict) or not profile:
        return "（没有额外设定）"
    return "\n".join(
        f"- {key}：{value}" for key, value in profile.items() if key != "relation_to_player"
    )


def _worry_block(worry) -> str:
    if not isinstance(worry, dict) or not worry.get("title"):
        return ""
    return (
        "你眼下的挂念（可自然流露，不必逐字复述，也不要主动报成任务）：\n"
        f"{worry.get('title')}\n\n"
    )


def _story_block(story_context: dict | None) -> str:
    """结构化上下文渲染：当前场景为唯一事实，只注入说话人自己的状态与公开历史。"""
    if not isinstance(story_context, dict) or not story_context:
        return ""
    sections: list[str] = []
    speaker = story_context.get("speaker") if isinstance(story_context.get("speaker"), dict) else None
    player = story_context.get("player") if isinstance(story_context.get("player"), dict) else None
    scene = story_context.get("scene") if isinstance(story_context.get("scene"), dict) else None
    state = (
        story_context.get("speaker_state")
        if isinstance(story_context.get("speaker_state"), dict)
        else None
    )
    history = story_context.get("history") if isinstance(story_context.get("history"), dict) else None

    if speaker or player:
        lines: list[str] = []
        player_name = str((player or {}).get("name") or "陈平")
        if speaker and speaker.get("relation_to_player"):
            lines.append(f"- 你与{player_name}的关系：{speaker['relation_to_player']}")
        if player and player.get("identity"):
            lines.append(
                f"- 玩家角色是{player_name}（{player['identity']}）；你只看到原主{player_name}，不知道魂穿。"
            )
        if player and player.get("identity_doubt"):
            lines.append("- 玩家刚否认认识你或质疑自己不是原主，必须按身份表现出惊疑与戒备，不得继续按原配/熟人剧本。")
        ego = player.get("ego") if isinstance(player, dict) else None
        if isinstance(ego, dict) and ego.get("name"):
            lines.append(
                f"- 你只知道眼前这具身体是{player_name}；你不知道他体内换了一个叫「{ego['name']}」的外来灵魂。"
            )
            lines.append(
                f"- 玩家（灵魂）的背景：{ego['name']}，前世{ego.get('past_life', '未知')}，"
                f"性格{ego.get('personality', '未知')}，金手指{ego.get('golden_finger', '未觉醒')}；"
                "这些只是给你的导演信息，NPC 绝不能说出或点破魂穿。"
            )
            if player.get("deviation_band"):
                lines.append(
                    f"- 玩家目前表现偏离原主：{player.get('deviation_band')}"
                    "（低=正常，中=起疑，高=强烈怀疑，但 NPC 只能通过语气/试探表现，不能直接断言被夺舍）。"
                )
        if speaker:
            lines.append(f"- 你此刻的位置：{speaker.get('where') or '不在玩家眼前'}")
            if speaker.get("present") is False:
                lines.append("- 你不在玩家眼前，不要描述你看不到的屋内细节。")
        if lines:
            sections.append("【对话对象与关系】\n" + "\n".join(lines))

    if scene:
        door_broken = bool(scene.get("door_broken"))
        zone = str(scene.get("zhaotu_zone") or "")
        zone_text = {
            "inside": "赵屠已经带人闯进屋里",
            "outside": "赵屠带人堵在门外",
            "dead": "赵屠已经不在",
            "elsewhere": "赵屠不在这里",
        }.get(zone, "赵屠不在眼前")
        lines = [
            f"- 所在地点：{scene.get('location', '')}",
            f"- 门板：{'已被踹破' if door_broken else '完好'}；{zone_text}",
        ]
        people = scene.get("people") or []
        if people:
            lines.append(
                "- 在场人物："
                + "；".join(
                    f"{person.get('name')}（{person.get('where')}，{person.get('state')}）"
                    for person in people
                )
            )
        if scene.get("situation"):
            lines.append(f"- 当前局势：{scene['situation']}")
        sections.append("【当前场景（唯一可信事实）】\n" + "\n".join(lines))

    if state:
        lines = []
        if state.get("goal"):
            lines.append(f"- 你眼下想做的事：{state['goal']}")
        if state.get("attitude"):
            lines.append(f"- 你对玩家的态度：{state['attitude']}")
        if state.get("mood"):
            lines.append(f"- 你此刻的情绪：{state['mood']}")
        if lines:
            sections.append("【你自己的状态】\n" + "\n".join(lines))

    if history:
        lines = []
        events = history.get("scene_events") or []
        if events:
            lines.append("按时间顺序发生的公开场景事实：")
            lines.extend(f"- {item}" for item in events)
        if history.get("last_summary"):
            lines.append(f"- 上一轮摘要：{history['last_summary']}")
        if lines:
            sections.append("【最近发生的场景事实】\n" + "\n".join(lines))

    if not sections:
        return ""
    return "\n\n".join(sections) + "\n\n"


def build_npc_prompt(
    npc: Npc,
    message: str,
    relation_value: int = 50,
    recent: list[str] | None = None,
    action_result=None,
    worry=None,
    story_context: dict | None = None,
) -> str:
    recent_lines = "\n".join(recent or []) or "（暂无）"
    realm = getattr(npc, "realm", "") or "炼气一层"
    brief = _action_brief(action_result)
    settlement = (
        "本轮规则结算（事实，必须自然体现在回应里，不得改动其中数值）：\n"
        f"{brief}\n\n"
        if brief
        else ""
    )
    context = story_context if isinstance(story_context, dict) else {}
    speaker_state = context.get("speaker_state") if isinstance(context.get("speaker_state"), dict) else {}
    player = context.get("player") if isinstance(context.get("player"), dict) else {}
    player_name = str(player.get("name") or "陈平")
    goal = str(speaker_state.get("goal") or npc.current_goal or "手头的事")
    attitude = str(speaker_state.get("attitude") or attitude_label(relation_value))
    return (
        f"你是{npc.name}，身份是{npc.role}，境界是{realm}。\n"
        f"性格：{npc.personality}\n"
        f"你眼下想做的事：{goal}\n"
        f"你对{player_name}的态度：{attitude}\n\n"
        f"以下是你的人物设定，是唯一可信的来源：\n{_profile_lines(npc)}\n\n"
        + _worry_block(worry)
        + _story_block(story_context)
        + f"最近你们的对话（按时间顺序）：\n{recent_lines}\n\n"
        + settlement
        + "规则：\n"
        "- 只输出你说的话，不超过120字。\n"
        "- 不要输出任何状态变更、指令、JSON。\n"
        "- 不要替玩家做决定，不要描述玩家没做的事。\n"
        "- 你的回应必须符合你的身份和当前正在做的事。\n"
        f"- 玩家角色就是{player_name}（原主身体，由外来魂穿控制）；NPC 只知道原主{player_name}，"
        "不知道魂穿，只觉得他言行可能反常。不要把玩家当成素不相识的外来修士。\n"
        f"- 口头上仍把玩家叫「{player_name}」或按既定关系称呼；只有玩家自己说出前世职业/现代词汇时，"
        "才可表现听不懂或困惑，不要主动提「灵魂」「穿越」「金手指」。\n"
        "- 以【当前场景（唯一可信事实）】为准：门已破、赵屠在屋里时，不得说赵屠在门外、"
        "踹门板或再次破门；不得重复已经发生过的动作。\n"
        "- 先直接回答玩家这次具体的话；如果玩家问你是谁或表现出失忆，按你与玩家的关系作出符合身份的反应"
        "（担心、确认异常或戒备），不要用第三方口吻介绍自己，也不要每轮重复自报家门；"
        "玩家否认认识你时，必须惊疑后退、护住要害或起疑，不得继续按原配妻子剧本催他顶门。\n"
        "- 延续最近对话里的情绪与立场，不要突然变回初次见面的客气口吻；最近对话里说过的话不要原样重复。\n"
        "- 只能使用上文给出的人物设定、当前场景与最近对话；没有出现的地点、人物、物品、事件"
        "（如卖房、暗格、短刃、毒草、旧伤）不要主动编造或提起。\n"
        "- 任何数值、阶段变化、任务进度、关系变化都以「本轮规则结算」为准，不得自行宣布结果；"
        "不要输出好感度、信任度等数字。\n"
        "- 绝不主动报出暗格、短刃、毒草、旧伤、计划等底牌与攻略；玩家没有明确试探或问起时，"
        "只表现情绪、怀疑与眼前处境。\n"
        "- 玩家主动问弱点或办法时，只可犹豫着透露半句模糊信息，不得列出完整解法或选项。\n"
        "- 玩家若问无关问题（年龄、身份、见闻、村中闲事等）：先回应他这句话；眼前有危险时先催他保命、"
        "表现紧张，但不要机械复读同一句保命话术，安全时再用符合身份的一句话回答。\n"
        "- 不要拒绝回答，也不要反复只复述你正在做的事；当前目标只是背景，"
        "不要每轮都强调“我正忙”“刚说了”。\n"
        "- 只输出你自己的话；规则旁白、阶段台词、其他角色的话不是你的台词，不要逐字复述。\n"
        "- 玩家若递来东西或提出帮忙，按「本轮规则结算」如实回应，不要自行决定收不收。\n\n"
        f"玩家说：{message}\n你的回应："
    )


def sanitize(reply: str) -> str:
    """三道校验之一：任何疑似状态指令或结构化输出都替换为通用回复。"""
    text = (reply or "").strip()
    if not text:
        return FALLBACK_REPLY
    if any(re.search(pattern, text) for pattern in STATE_CHANGE_PATTERNS):
        return FALLBACK_REPLY
    return text[:MAX_REPLY_LENGTH]


GREETING_KEYWORDS = ("你好", "您好", "在吗", "嗨", "喂", "见过")
AGE_KEYWORDS = ("多大", "年龄", "年纪", "几岁", "岁数")
IDENTITY_KEYWORDS = ("你是谁", "叫什么", "名字", "身份", "哪来的", "什么人")
THANKS_KEYWORDS = ("谢谢", "多谢", "感谢", "辛苦")
DOING_KEYWORDS = ("在干嘛", "在干什么", "在做什么", "干嘛", "忙什么", "忙啥", "近况", "今天在", "做什么")
DANGER_STAGES = (
    "debt_collection",
    "humiliate_and_test",
    "degrade_and_take",
    "violent_force",
)


def _in_danger(story_context: dict | None) -> bool:
    if not isinstance(story_context, dict):
        return False
    if story_context.get("ending"):
        return False
    return str(story_context.get("stage") or "") in DANGER_STAGES


def template_reply(
    npc: Npc,
    message: str,
    relation_value: int = 50,
    action_result=None,
    worry=None,
    story_context: dict | None = None,
) -> str:
    """无 LLM 或 LLM 失败时的规则模板：按问题类别与 current_goal 生成不同句子，避免固定复读。"""
    text = (message or "").strip()
    if not text:
        return FALLBACK_REPLY
    attitude = attitude_label(relation_value)
    context = story_context if isinstance(story_context, dict) else {}
    speaker_state = context.get("speaker_state") if isinstance(context.get("speaker_state"), dict) else {}
    goal = str(speaker_state.get("goal") or npc.current_goal or "").strip() or "手头的事"

    # 剧情规则结算后的模板回话：不把挂念/阶段台词当 NPC 原话逐字复述
    if text.startswith("（刚刚发生："):
        brief = _action_brief(action_result)
        if brief:
            return sanitize(f"（{attitude}地顿了顿）{npc.name}道：「这事我记下了，你先说你的。」")
        return sanitize(f"（{attitude}地沉吟片刻）{npc.name}没有接话。")

    # 危险阶段的闲聊/无关问题：按当前场景事实催促，不报底牌、不列选项、不从容长谈
    if _in_danger(story_context):
        scene = context.get("scene") if isinstance(context.get("scene"), dict) else {}
        zone = str(scene.get("zhaotu_zone") or "")
        inside = bool(scene.get("door_broken")) or zone == "inside"
        if zone == "dead":
            threat = "眼前的事还没完"
        elif inside:
            threat = "赵屠就在屋里"
        elif zone == "outside":
            threat = "赵屠就在门外"
        else:
            threat = "眼前的事还没完"
        if getattr(npc, "id", "") == "npc_suwan":
            if any(keyword in text for keyword in IDENTITY_KEYWORDS) or any(
                keyword in text for keyword in ("你是谁", "很熟吗", "不认识你", "不认得你", "你不是")
            ):
                return sanitize(
                    "（后退半步，手护住袖口，眼神发紧）苏晚道："
                    "「你……怎么连我都不认得了？还是撞坏了脑子？」"
                )
            gaze = "死死盯着屋里的赵屠" if inside else "死死盯着门板"
            return sanitize(
                f"（声音发紧，{gaze}）苏晚道：「都什么时候了，还问这个！"
                f"{threat}，先想法子保住命再说。」"
            )
        return sanitize(
            f"（压低声音，神色紧绷）{npc.name}道：「眼下不是闲谈的时候，先应付眼前的人再说！」"
        )

    if any(keyword in text for keyword in GREETING_KEYWORDS):
        draft = f"（{attitude}地点头）{npc.name}道：「{npc.role}这儿事多，有话直说。」"
    elif any(keyword in text for keyword in AGE_KEYWORDS):
        draft = (
            f"（{attitude}地瞥你一眼）{npc.name}道："
            f"「问这个作甚？我在{npc.role}这位置也守了些年头了。」"
        )
    elif any(keyword in text for keyword in IDENTITY_KEYWORDS):
        draft = f"（{attitude}地应道）{npc.name}道：「我是{npc.name}（{npc.role}），你问这个做什么？」"
    elif any(keyword in text for keyword in THANKS_KEYWORDS):
        draft = f"（{attitude}地笑了笑）{npc.name}道：「举手之劳，别耽误我{goal}。」"
    elif any(keyword in text for keyword in DOING_KEYWORDS):
        draft = f"（{attitude}地抹了把汗）{npc.name}道：「正{goal}，哪有空闲扯。」"
    else:
        draft = (
            f"（{attitude}地看了你一眼，仍{goal}）{npc.name}道："
            "「这事我一时说不上来，你先说点别的。」"
        )
    if _action_brief(action_result):
        draft = f"{draft}（{npc.name}神色微动，把这事记在了心里。）"
    return sanitize(draft)


class StubNarrator:
    """无外部 LLM 凭据时的确定性叙事实现，回复按问题类别与 NPC 当前目标变化。"""

    source = "template"

    def reply(
        self,
        npc: Npc,
        message: str,
        relation_value: int = 50,
        recent: list[str] | None = None,
        action_result=None,
        worry=None,
        story_context: dict | None = None,
    ) -> str:
        return template_reply(
            npc, message, relation_value, action_result, worry,
            story_context=story_context,
        )


def get_narrator(provider: str = "stub") -> Narrator:
    """叙事器工厂：MVP 仅提供 stub；真实 LLM 适配器在接入凭据后注册于此。"""
    if provider != "stub":
        raise ValueError(f"暂未支持的叙事器 provider：{provider}（当前 MVP 仅支持 stub）")
    return StubNarrator()
