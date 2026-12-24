"""V3 对话意图路由测试：自由输入确定性映射到剧情 action_key，问句不误触。"""

from __future__ import annotations

import pytest

from app.modules.xiuxian.services.talk_intent import is_question, match_story_action


@pytest.mark.parametrize(
    ("npc_id", "message", "expected_action", "expected_params"),
    [
        ("npc_zhaotu", "我给赵屠十块灵石", "pay_money", {"amount": 10}),
        ("npc_zhaotu", "咬紧牙关，一文不给", "refuse", {}),
        ("npc_zhaotu", "滚出去", "refuse", {}),
        ("npc_suwan", "护住苏晚", "protect_suwan", {}),
        ("npc_zhaotu", "喝骂赵屠", "scold_zhaotu", {}),
        ("npc_suwan", "说起只有我知道的旧事", "show_memory", {"target_npc_id": "npc_suwan"}),
        ("npc_shibo", "提起陈平父亲的旧事", "show_memory", {"target_npc_id": "npc_shibo"}),
        ("npc_suwan", "翻灶台暗格找地契", "search_house", {"target": "stove"}),
        ("npc_suwan", "翻旧木箱", "search_house", {"target": "trunk"}),
        ("npc_suwan", "把地契藏好", "hide_deed", {}),
        ("npc_zhaotu", "去村口", "move", {"location": "village_entrance"}),
        ("npc_zhaotu", "去肉铺", "move", {"location": "butcher_shop"}),
        ("npc_zhaotu", "回屋", "move", {"location": "home"}),
        ("npc_shibo", "向石伯求助要路引", "ask_shibo", {}),
        ("npc_shibo", "替石伯还他儿子的债", "pay_son_debt", {}),
        ("npc_shibo", "当众揭发赵屠", "expose_zhaotu", {}),
        ("npc_zhaotu", "收买赵大", "bribe_thug", {"target_npc_id": "npc_zhaoda"}),
        ("npc_zhaotu", "挑拨赵大赵二内讧", "provoke_thugs", {}),
        ("npc_suwan", "我们合计一下", "collude_suwan", {"plan": "feign_obey"}),
        ("npc_suwan", "我们合计一起逃出村", "collude_suwan", {"plan": "flee_with_player"}),
        ("npc_zhaotu", "偷袭赵屠", "ambush_zhaotu", {}),
        ("npc_zhaotu", "正面打赵屠", "fight_zhaotu", {}),
        ("npc_suwan", "示意苏晚动手", "suwan_strike", {}),
        ("npc_suwan", "我去采毒草", "gather_poison_herb", {}),
        ("npc_suwan", "把毒草交给苏晚", "prepare_poison", {}),
        ("npc_suwan", "让残魂全力协作", "use_soul_coop", {}),
        ("npc_suwan", "夺舍赵屠", "attempt_possess_zhaotu", {}),
        ("npc_suwan", "我们一起逃", "flee_with_suwan", {}),
        ("npc_suwan", "我独自逃出村", "flee_alone", {}),
        ("npc_zhaotu", "签下卖身契", "sign_indenture", {}),
        ("npc_zhaotu", "卖祖屋", "sell_house", {}),
        ("npc_zhaotu", "交出苏晚", "hand_over_suwan", {}),
        ("npc_suwan", "你带走呗，反正我不认识她", "hand_over_suwan", {}),
        ("npc_zhaotu", "把她交给你，我不管了", "hand_over_suwan", {}),
        ("npc_zhaotu", "跪地求饶", "kneel", {}),
        ("npc_zhaotu", "假意暴露顺从", "feign_obey", {}),
        ("npc_zhaotu", "我答应你", "accept_terms", {}),
        # 输入化后新增：通用动作、渐进取证与自然表达
        ("npc_suwan", "环顾四周", "look_around", {}),
        ("npc_suwan", "凝神细听门外", "listen_outside", {}),
        ("npc_suwan", "盘膝打坐", "meditate", {}),
        ("npc_suwan", "看看屋里有什么", "search_house", {"target": "survey"}),
        ("npc_suwan", "搜一下", "search_house", {"target": "survey"}),
        ("npc_suwan", "摸苏晚袖子", "probe_suwan_sleeve", {}),
        ("npc_suwan", "回忆原主旧伤", "recall_soul_memory", {}),
        ("npc_suwan", "跟苏晚合计假装答应", "collude_suwan", {"plan": "feign_obey"}),
        ("npc_suwan", "跟苏晚合计一起逃出村", "collude_suwan", {"plan": "flee_with_player"}),
        ("npc_zhaotu", "给赵屠交三十灵石", "pay_money", {"amount": 30}),
        ("npc_zhaotu", "我先下手打他", "fight_zhaotu", {}),
        ("npc_zhaotu", "趁其不备偷袭", "ambush_zhaotu", {}),
        ("npc_suwan", "我想要找刀防身", "search_house", {"target": "room"}),
    ],
)
def test_match_story_action_maps_free_text(
    npc_id: str, message: str, expected_action: str, expected_params: dict
) -> None:
    matched = match_story_action(npc_id, message)
    assert matched is not None, message
    action, params = matched
    assert action == expected_action
    assert params == expected_params


def test_questions_and_small_talk_are_not_matched() -> None:
    assert is_question("你多大了") is True
    assert match_story_action("npc_zhaotu", "赵屠你多大了") is None
    assert match_story_action("npc_suwan", "你是谁") is None
    assert match_story_action("npc_shibo", "今天天气如何") is None
    assert match_story_action("npc_suwan", "你今年多大了？") is None
    assert match_story_action("npc_suwan", "今天天气怎么样？") is None
    assert match_story_action("npc_zhaotu", "") is None


def test_identity_doubt_detection_excludes_hand_over_suwan() -> None:
    from app.modules.xiuxian.services.talk_intent import is_identity_doubt

    assert is_identity_doubt("你是谁") is True
    assert is_identity_doubt("你谁啊，还让我帮你，我们很熟吗？") is True
    assert is_identity_doubt("你不是陈平吧？") is True
    assert is_identity_doubt("不认识她，你带走呗") is False
    assert is_identity_doubt("你多大了？") is False
    assert is_identity_doubt("环顾四周") is False
