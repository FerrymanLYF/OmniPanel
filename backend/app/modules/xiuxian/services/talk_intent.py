"""V3 对话意图路由：把玩家自由输入映射为规则层 action_key + params。

边界：
- 只做确定性关键词/正则识别，不调用 LLM；
- 问句与闲聊不命中，交给普通对话/LLM；
- 是否生效、数值与结果完全由 StoryService 规则裁决。
"""

from __future__ import annotations

import re

QUESTION_HINTS = (
    "？", "?", "吗", "怎么", "为什么", "什么", "谁", "哪", "多少", "是不是",
    "能不能", "可不可以", "要不要", "好不好", "行不行", "几岁", "多大",
)
EXPLICIT_ACTION_HINTS = (
    "把苏晚", "交出苏晚", "跟我走", "跟我一起", "去村口", "去肉铺", "回屋",
    "带苏晚", "抢", "偷袭", "杀了", "刺他", "毒死", "夺舍",
)


def is_question(text: str) -> bool:
    if any(hint in text for hint in EXPLICIT_ACTION_HINTS):
        return False
    return any(hint in text for hint in QUESTION_HINTS)


def _amount(text: str) -> int:
    match = re.search(r"(\d+)\s*(?:块|个)?\s*(?:灵石|银子|钱)?", text)
    if match:
        try:
            value = int(match.group(1))
            if 1 <= value <= 1000:
                return value
        except ValueError:
            pass
    return 10


def match_story_action(npc_id: str, message: str) -> tuple[str, dict] | None:
    """识别 V3 行动指令；命中返回 (action, params)，闲聊/问句返回 None。"""
    text = (message or "").strip()
    if not text:
        return None
    if is_question(text):
        return None

    # 地点切换
    if any(word in text for word in ("去村口", "到村口", "往村口")):
        return ("move", {"location": "village_entrance"})
    if any(word in text for word in ("去肉铺", "到肉铺", "去赵屠肉铺", "找赵屠")):
        return ("move", {"location": "butcher_shop"})
    if any(word in text for word in ("回屋", "回家", "回土屋", "回屋去")):
        return ("move", {"location": "home"})

    # 搜屋
    if any(word in text for word in ("灶台", "暗格", "地契藏在")):
        if any(word in text for word in ("翻", "搜", "找", "摸", "看")):
            return ("search_house", {"target": "stove"})
    if any(word in text for word in ("木箱", "箱子", "碎银", "藏钱")):
        if any(word in text for word in ("翻", "搜", "找", "看")):
            return ("search_house", {"target": "trunk"})
    if any(word in text for word in ("找刀", "找家伙", "厨刀", "趁手", "搜屋", "翻翻屋里", "找找屋里")):
        return ("search_house", {"target": "room"})
    if "藏" in text and "地契" in text:
        return ("hide_deed", {})

    # 残魂协作
    if ("残魂" in text or "原主" in text) and any(word in text for word in ("配合", "协作", "并肩", "全力", "帮我", "一起上")):
        return ("use_soul_coop", {})

    # 夺舍
    if any(word in text for word in ("夺舍", "魂穿")) and "赵屠" in text:
        return ("attempt_possess_zhaotu", {})

    # 合谋（需先于逃跑判断，避免「合计一起逃」被路由成直接逃跑）
    if any(word in text for word in ("合谋", "合计", "商量", "串通", "一起对付", "联手")) and (
        "苏晚" in text or "晚娘" in text or npc_id == "npc_suwan"
    ):
        params = {}
        if any(word in text for word in ("逃", "跑", "离开", "出村")):
            params["plan"] = "flee_with_player"
        return ("collude_suwan", params)

    # 逃跑
    if any(word in text for word in ("逃", "跑", "离开", "出村", "走人")):
        if any(word in text for word in ("苏晚", "晚娘", "一起", "带她", "带上")):
            return ("flee_with_suwan", {})
        return ("flee_alone", {})

    # 背叛/退让
    if "卖身契" in text or "签契" in text or "按手印" in text:
        return ("sign_indenture", {})
    if ("卖" in text and any(word in text for word in ("房", "屋", "祖屋", "宅"))) or "卖房" in text:
        return ("sell_house", {})
    if any(word in text for word in ("交出苏晚", "把苏晚交", "把苏晚给", "让苏晚跟他", "把苏晚送")):
        return ("hand_over_suwan", {})
    if any(word in text for word in ("跪", "求饶", "磕头")):
        return ("kneel", {})
    if any(word in text for word in ("假意", "假装答应", "假装顺从", "先答应他")):
        return ("feign_obey", {})
    if any(word in text for word in ("忍了", "我答应", "答应你", "应下", "同意", "陪夜", "再陪", "听你的")):
        return ("accept_terms", {})

    # 苏晚/暗杀
    if any(word in text for word in ("示意苏晚", "让苏晚动手", "苏晚动手", "动手吧", "刺他", "杀了他")) and any(
        word in text for word in ("苏晚", "动手", "刺", "杀")
    ):
        if "示意" in text or "苏晚" in text or "动手吧" in text:
            return ("suwan_strike", {})
    if "毒草" in text and any(word in text for word in ("采", "找", "摘")):
        return ("gather_poison_herb", {})
    if "毒草" in text and any(word in text for word in ("交给", "递给", "给苏晚", "下毒", "用上")):
        return ("prepare_poison", {})
    # 石伯/喽啰
    if any(word in text for word in ("挑拨", "内讧", "离间")) and any(word in text for word in ("赵大", "赵二", "喽啰", "他们")):
        return ("provoke_thugs", {})
    if any(word in text for word in ("收买", "塞钱", "给钱")) and any(word in text for word in ("赵大", "赵二")):
        target = "npc_zhaoda" if "赵大" in text else "npc_zhaoer"
        return ("bribe_thug", {"target_npc_id": target})
    if any(word in text for word in ("收买", "塞钱", "给钱")) and ("石伯" in text or npc_id == "npc_shibo"):
        return ("bribe_shibo", {})
    if any(word in text for word in ("替石伯", "还他儿子", "还石伯", "他儿子的债", "替他还债")):
        return ("pay_son_debt", {})
    if any(word in text for word in ("揭发", "揭露", "揭穿", "当众说", "当着大家")):
        return ("expose_zhaotu", {})
    if any(word in text for word in ("求助", "找石伯", "求石伯", "要路引", "路引", "帮忙")) and (
        "石伯" in text or npc_id == "npc_shibo"
    ):
        return ("ask_shibo", {})
    if any(word in text for word in ("护住苏晚", "挡在苏晚", "保护苏晚", "别碰她", "护着苏晚")):
        return ("protect_suwan", {})

    # 记忆
    if any(word in text for word in ("只有我知道", "原主", "以前的事", "旧事", "他的父亲", "父亲当年", "陈平父亲", "小时候")):
        target = "npc_shibo" if ("石伯" in text or npc_id == "npc_shibo") else "npc_suwan"
        return ("show_memory", {"target_npc_id": target})

    # 动手
    if any(word in text for word in ("偷袭", "偷打", "背后下手", "捅他", "给他一下")):
        return ("ambush_zhaotu", {})
    if any(word in text for word in ("硬拼", "拼命", "正面打", "跟赵屠拼", "打赵屠", "动手打")) or (
        "打" in text and "赵屠" in text and "偷袭" not in text
    ):
        return ("fight_zhaotu", {})

    # 骂赵屠/拒给/交钱
    if any(word in text for word in ("骂", "喝骂", "顶撞", "回怼", "呸")) and ("赵屠" in text or npc_id == "npc_zhaotu"):
        return ("scold_zhaotu", {})
    if any(word in text for word in ("不给", "不交", "一文不给", "没钱", "拒绝", "滚出去", "休想")):
        return ("refuse", {})
    if any(word in text for word in ("给他钱", "交钱", "给钱", "还钱", "交灵石", "给灵石", "交出灵石", "还债", "把灵石")) or (
        "灵石" in text and any(word in text for word in ("给", "交", "还", "付"))
    ):
        return ("pay_money", {"amount": _amount(text)})

    return None
