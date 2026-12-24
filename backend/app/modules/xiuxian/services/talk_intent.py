"""V3 对话意图路由：把玩家自由输入映射为规则层 action_key + params。

边界：
- 只做确定性关键词/正则识别，不调用 LLM；
- 问句与闲聊不命中，交给普通对话/LLM（并触发时间压迫）；
- 是否生效、数值与结果完全由 StoryService 规则裁决。
"""

from __future__ import annotations

import re

QUESTION_HINTS = (
    "？", "?", "吗", "怎么", "为什么", "什么", "谁", "哪", "多少", "是不是",
    "能不能", "可不可以", "要不要", "好不好", "行不行", "几岁", "多大",
    "年龄", "年纪", "岁数", "今年", "名字", "这是哪", "哪个村",
)
EXPLICIT_ACTION_HINTS = (
    "把苏晚", "交出苏晚", "跟我走", "跟我一起", "去村口", "去肉铺", "回屋",
    "带苏晚", "抢", "偷袭", "杀了", "刺他", "毒死", "夺舍",
    "环顾四周", "观察四周", "搜一下", "看看屋里", "翻翻屋里", "搜屋",
    "翻灶台", "翻木箱", "找刀", "找家伙", "摸苏晚", "袖子", "袖口",
    "回忆", "旧伤", "左肋", "残魂", "打坐", "听门外", "假装", "合计",
    "护住苏晚", "给赵屠", "交钱", "动手吧", "动手打", "护着苏晚",
)

_CN_DIGITS = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_ATTACK_BLOCKERS = ("打坐", "打量", "打听", "打开", "打发", "打招呼", "打伞")
IDENTITY_DOUBT_HINTS = (
    "你是谁", "你谁", "我们很熟吗", "很熟吗", "不认识你", "不认得你",
    "我们认识吗", "你不是", "换了个人", "变了个", "失忆", "装什么傻",
    "你是陈平吗", "你到底是谁",
)
IDENTITY_DOUBT_EXCLUSIONS = (
    "不认识她", "不认识苏晚", "不管她", "不要她", "随你便", "你带走",
)


def is_identity_doubt(text: str) -> bool:
    """识别玩家质疑/否认与原主身份的发言；不替代行动路由，只触发规则后果。"""
    content = (text or "").strip()
    if not content or any(word in content for word in IDENTITY_DOUBT_EXCLUSIONS):
        return False
    return any(word in content for word in IDENTITY_DOUBT_HINTS)


def is_question(text: str) -> bool:
    if any(hint in text for hint in EXPLICIT_ACTION_HINTS):
        return False
    return any(hint in text for hint in QUESTION_HINTS)


def _cn_to_int(raw: str) -> int | None:
    """解析常见中文数字（十/一十五/二十/三十等）。"""
    if not raw:
        return None
    if "百" in raw:
        head, _, tail = raw.partition("百")
        hundreds = _CN_DIGITS.get(head, 1) if head else 1
        rest = _cn_to_int(tail) if tail else 0
        return hundreds * 100 + (rest or 0)
    if "十" in raw:
        head, _, tail = raw.partition("十")
        tens = 10 if not head else _CN_DIGITS.get(head, 1) * 10
        ones = 0 if not tail else _CN_DIGITS.get(tail, 0)
        return tens + ones
    if len(raw) == 1:
        return _CN_DIGITS.get(raw)
    return None


def _amount(text: str) -> int:
    match = re.search(r"(\d+)\s*(?:块|个)?\s*(?:灵石|银子|钱)?", text)
    if match:
        try:
            value = int(match.group(1))
            if 1 <= value <= 1000:
                return value
        except ValueError:
            pass
    cn = re.search(r"([零一二两三四五六七八九十百]+)\s*(?:块|个)?\s*(?:灵石|银子|钱)", text)
    if cn:
        value = _cn_to_int(cn.group(1))
        if value is not None and 1 <= value <= 1000:
            return value
    return 10


def match_story_action(npc_id: str, message: str) -> tuple[str, dict] | None:
    """识别 V3 行动指令；命中返回 (action, params)，闲聊/问句返回 None。"""
    text = (message or "").strip()
    if not text:
        return None
    if is_question(text):
        return None

    # 通用动作（最前，避免被“找/看/打”等宽泛词劫持）
    if any(word in text for word in ("环顾四周", "观察四周", "四处看看", "看看四周")):
        return ("look_around", {})
    if any(word in text for word in ("凝神细听门外", "听听门外", "门外动静", "细听门外", "倾听门外", "听门外")):
        return ("listen_outside", {})
    if any(word in text for word in ("打坐", "吐纳", "修炼", "练功", "引气")):
        return ("meditate", {})

    # 地点切换
    if any(word in text for word in ("去村口", "到村口", "往村口")):
        return ("move", {"location": "village_entrance"})
    if any(word in text for word in ("去肉铺", "到肉铺", "去赵屠肉铺", "去赵屠的肉铺", "往肉铺")):
        return ("move", {"location": "butcher_shop"})
    if any(word in text for word in ("回屋", "回家", "回土屋", "回屋去")):
        return ("move", {"location": "home"})

    # 试探苏晚袖口/手（先于搜屋找武器与普通观察）
    if (
        any(word in text for word in ("摸苏晚", "摸她袖", "袖子", "袖口", "她袖", "看她的手", "她的手"))
        or ("袖" in text and any(word in text for word in ("苏晚", "晚娘", "她", "藏")))
    ):
        if "苏晚" in text or "晚娘" in text or "她" in text or "袖" in text or npc_id == "npc_suwan":
            return ("probe_suwan_sleeve", {})

    # 搜屋：先具体藏匿点，再泛搜
    if any(word in text for word in ("灶台", "暗格", "砖缝", "地契藏在")):
        if any(word in text for word in ("翻", "搜", "找", "摸", "看", "掀", "抠", "拿", "取")):
            return ("search_house", {"target": "stove"})
    if any(word in text for word in ("木箱", "箱子", "碎银", "藏钱")):
        if any(word in text for word in ("翻", "搜", "找", "看", "打开", "摸")):
            return ("search_house", {"target": "trunk"})
    if any(word in text for word in ("找刀", "找家伙", "厨刀", "趁手", "防身", "找把刀", "找武器", "找把武器")):
        return ("search_house", {"target": "room"})
    if any(word in text for word in ("搜一下", "搜屋", "翻翻屋里", "找找屋里", "看看屋里有什么", "屋里有什么", "看看家里", "找找东西", "瞧瞧屋里")) or (
        any(word in text for word in ("搜", "翻", "找")) and any(word in text for word in ("屋里", "家里", "屋子"))
    ):
        return ("search_house", {"target": "survey"})
    if "藏" in text and "地契" in text:
        return ("hide_deed", {})

    # 残魂协作/夺舍
    if ("残魂" in text or "原主" in text) and any(word in text for word in ("配合", "协作", "并肩", "全力", "帮我", "一起上")):
        return ("use_soul_coop", {})
    if any(word in text for word in ("夺舍", "魂穿")) and "赵屠" in text:
        return ("attempt_possess_zhaotu", {})

    # 记忆：向具体人物说旧事优先，其余走残魂回忆（半截画面）
    if any(word in text for word in ("只有我知道", "只有原主知道", "说起原主记忆", "以前的事", "旧事", "他的父亲", "父亲当年", "陈平父亲", "小时候")):
        target = "npc_shibo" if ("石伯" in text or npc_id == "npc_shibo") else "npc_suwan"
        return ("show_memory", {"target_npc_id": target})
    if any(word in text for word in ("残魂", "记忆", "回忆", "想起", "弱点", "旧伤", "左肋", "原主", "感应")):
        return ("recall_soul_memory", {})

    # 与苏晚合谋（需先于逃跑/退让/暗杀判断，避免“合计一起逃”被劫持）
    if any(word in text for word in ("合谋", "合计", "商量", "串通", "一起对付", "联手", "假装", "假意", "引开", "演戏", "配合", "骗")) and (
        "苏晚" in text or "晚娘" in text or npc_id == "npc_suwan"
    ):
        params = {}
        if any(word in text for word in ("逃", "跑", "离开", "出村")):
            params["plan"] = "flee_with_player"
        else:
            params["plan"] = "feign_obey"
        return ("collude_suwan", params)

    # 逃跑
    if any(word in text for word in ("逃", "跑", "离开", "出村", "走人", "翻窗", "后门")):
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
    if any(word in text for word in ("不认识她", "不管她", "不要她", "随你便", "你带走呗", "你带走吧")):
        return ("hand_over_suwan", {})
    if any(word in text for word in ("带走", "领走", "交给你", "随你处置", "送给你", "让给你")) and any(
        word in text for word in ("她", "苏晚", "晚娘", "媳妇", "女人")
    ):
        return ("hand_over_suwan", {})
    if any(word in text for word in ("跪", "求饶", "磕头")):
        return ("kneel", {})
    if any(word in text for word in ("假意", "假装答应", "假装顺从", "先答应他", "装孙子")):
        return ("feign_obey", {})
    if any(word in text for word in ("忍了", "我忍", "先忍", "不反抗", "我答应", "答应你", "应下", "同意", "陪夜", "陪一晚", "再陪", "听你的", "顺从")):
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

    # 石伯/喽啰/护人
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

    # 动手：偷袭优先，再正面硬拼（排除“打坐/打量/打听”等误伤）
    if any(word in text for word in ("偷袭", "偷打", "背后下手", "捅他", "给他一下", "趁其不备", "趁他不备", "从背后")):
        return ("ambush_zhaotu", {})
    attack_text = text
    for blocker in _ATTACK_BLOCKERS:
        attack_text = attack_text.replace(blocker, "")
    if any(word in attack_text for word in ("硬拼", "拼命", "正面打", "跟赵屠拼", "打赵屠", "动手打", "先下手", "硬刚", "跟他拼", "杀了他", "砍他", "砸他", "撞他", "踹他", "掐他", "咬他")) or (
        any(word in attack_text for word in ("打他", "杀他", "打", "杀", "刺", "砍", "砸", "撞", "踹"))
        and ("赵屠" in attack_text or npc_id == "npc_zhaotu")
        and not any(word in attack_text for word in ("不打", "别打", "不要打"))
    ):
        return ("fight_zhaotu", {})

    # 骂赵屠/拒给/交钱
    if any(word in text for word in ("骂", "喝骂", "顶撞", "回怼", "呸")) and ("赵屠" in text or npc_id == "npc_zhaotu"):
        return ("scold_zhaotu", {})
    if any(word in text for word in ("不给", "不交", "一文不给", "没钱", "拒绝", "滚出去", "休想")):
        return ("refuse", {})
    if any(word in text for word in ("给他钱", "交钱", "给钱", "还钱", "交灵石", "给灵石", "交出灵石", "还债", "把灵石", "宽限", "抵债", "交出去")) or (
        "灵石" in text and any(word in text for word in ("给", "交", "还", "付", "凑"))
    ):
        return ("pay_money", {"amount": _amount(text)})

    return None
