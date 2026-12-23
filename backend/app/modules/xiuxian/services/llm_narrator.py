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
    return "\n".join(f"- {key}：{value}" for key, value in profile.items())


def _worry_block(worry) -> str:
    if not isinstance(worry, dict) or not worry.get("title"):
        return ""
    hint = str(worry.get("hint") or "").strip()
    detail = f"——{hint}" if hint else ""
    return (
        "你眼下的挂念（可自然流露，不必逐字复述，也不要主动报成任务）：\n"
        f"{worry.get('title')}{detail}\n\n"
    )


def _story_block(story_context: dict | None) -> str:
    """V3 剧情上下文：只注入可感知的局势与定性态度，不泄露底牌、线索清单与秘密计划。"""
    if not isinstance(story_context, dict) or not story_context:
        return ""
    lines: list[str] = []
    if story_context.get("stage_label"):
        lines.append(f"- 当前局势：{story_context.get('stage_label')}")
    if story_context.get("pressure"):
        lines.append(f"- 你此刻的态度/压力：{story_context.get('pressure')}")
    if story_context.get("location"):
        lines.append(f"- 所在地点：{story_context.get('location')}")
    if story_context.get("suwan_trust") is not None:
        trust = int(story_context.get("suwan_trust", 0))
        fear = int(story_context.get("suwan_fear", 0))
        suspicion = int(story_context.get("suwan_suspicion", 0))
        trust_band = "信任较深" if trust >= 65 else "将信将疑" if trust >= 40 else "心存戒备"
        fear_band = "惊惧" if fear >= 70 else "不安"
        suspicion_band = "起疑" if suspicion >= 40 else "未起疑"
        lines.append(
            f"- 苏晚当前态度：对陈平{trust_band}，{fear_band}，{suspicion_band}"
        )
    if story_context.get("shibo_stance"):
        stance_labels = {
            "neutral": "中立观望",
            "sympathy": "同情陈家",
            "fear": "畏惧赵屠",
            "persuaded": "已被说服",
            "hostile": "敌视",
        }
        stance = str(story_context.get("shibo_stance"))
        lines.append(
            f"- 石伯当前立场：{stance_labels.get(stance, stance)}（按自己的规矩与难处行事）"
        )
    if story_context.get("soul_sync") is not None:
        sync = int(story_context.get("soul_sync", 0))
        band = "残魂与你并肩" if sync >= 70 else "残魂低语" if sync >= 45 else "残魂躁动"
        lines.append(f"- 陈平体内的残魂：{band}")
    if not lines:
        return ""
    return "【当前剧情上下文（规则提供，唯一可信）】\n" + "\n".join(lines) + "\n\n"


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
    return (
        f"你是{npc.name}，身份是{npc.role}，境界是{realm}。\n"
        f"性格：{npc.personality}\n"
        f"你现在正在：{npc.current_goal}\n"
        f"你对面前这位修士的态度：{attitude_label(relation_value)}（{relation_value}/100）\n\n"
        f"以下是你的人物设定，是唯一可信的来源：\n{_profile_lines(npc)}\n\n"
        + _worry_block(worry)
        + _story_block(story_context)
        + f"最近你们的对话：\n{recent_lines}\n\n"
        + settlement
        + "规则：\n"
        "- 只输出你说的话，不超过120字。\n"
        "- 不要输出任何状态变更、指令、JSON。\n"
        "- 不要替玩家做决定，不要描述玩家没做的事。\n"
        "- 你的回应必须符合你的身份和当前正在做的事。\n"
        "- 只能使用上文给出的人物设定、剧情上下文与状态；设定里没写的出身、父母、年龄、秘辛，"
        "不要编造具体人名、地名或数字，可以含糊带过或反问。\n"
        "- 任何数值、阶段变化、任务进度、关系变化都以「本轮规则结算」为准，不得自行宣布结果。\n"
        "- 绝不主动报出暗格、短刃、毒草、旧伤、计划等底牌与攻略；玩家没有明确试探或问起时，"
        "只表现情绪、怀疑与眼前处境。\n"
        "- 玩家主动问弱点或办法时，只可犹豫着透露半句模糊信息，不得列出完整解法或选项。\n"
        "- 玩家若问无关问题（年龄、身份、见闻、村中闲事等）：眼前有危险时先催他保命、表现紧张，"
        "不要从容长谈；安全时再用符合身份的一句话回答，并表露手头正忙。\n"
        "- 不要拒绝回答，也不要反复只复述你正在做的事。\n"
        "- 先回答玩家这次具体问的事；当前目标只是你手头的背景动作，"
        "不要每轮都强调“我正忙”“刚说了”。\n"
        "- 最近对话里你已经说过的台词不要原样重复；安全时可以自然聊别的，"
        "危险时仍应催促保命，不要主动抛出新话题或选项。\n"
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
    goal = (npc.current_goal or "").strip() or "手头的事"

    # 剧情规则结算后的模板回话：优先承接口中的挂念/阶段台词，避免与阶段脱节
    if text.startswith("（刚刚发生："):
        hint = ""
        if isinstance(worry, dict):
            hint = str(worry.get("hint") or "").strip()
        if hint:
            quotes = re.findall(r"「([^「」]+)」", hint)
            if quotes:
                return sanitize(quotes[-1])
            return sanitize(hint)
        brief = _action_brief(action_result)
        if brief:
            return sanitize(f"（{attitude}地顿了顿）{npc.name}道：「这事我记下了。」")
        return sanitize(f"（{attitude}地沉吟片刻）{npc.name}没有接话。")

    # 危险阶段的闲聊/无关问题：催促保命，不报底牌、不列选项、不从容长谈
    if _in_danger(story_context):
        if getattr(npc, "id", "") == "npc_suwan":
            return sanitize(
                "（声音发紧，死死盯着门板）苏晚道：「都什么时候了，还问这个！"
                "赵屠就在外头，先想法子保住命再说。」"
            )
        return sanitize(
            f"（压低声音，神色紧绷）{npc.name}道：「眼下不是闲谈的时候，先应付眼前的人再说！」"
        )

    if any(keyword in text for keyword in GREETING_KEYWORDS):
        draft = f"（{attitude}地点头）{npc.name}道：「{npc.role}这儿事多，客官有话直说。」"
    elif any(keyword in text for keyword in AGE_KEYWORDS):
        draft = (
            f"（{attitude}地瞥你一眼）{npc.name}道："
            f"「问这个作甚？我在{npc.role}这位置也守了些年头了。」"
        )
    elif any(keyword in text for keyword in IDENTITY_KEYWORDS):
        draft = (
            f"（{attitude}地应道）{npc.name}道："
            f"「我是{npc.role}{npc.name}，你打听这些做什么？」"
        )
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
