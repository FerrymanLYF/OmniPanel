"""真实 LLM 接入测试：请求解析、状态指令过滤、失败兜底与严格模式配置校验。

全部离线执行：用 monkeypatch 替换 urllib 的 urlopen，不依赖真实密钥与网络。
"""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path

import pytest

from app.core.config import load_settings
from app.modules.xiuxian.models.xiuxian import Npc
from app.modules.xiuxian.services.llm_narrator import FALLBACK_REPLY, sanitize
from app.modules.xiuxian.services.llm_provider import (
    LLMConfigError,
    OpenAICompatibleNarrator,
    create_narrator,
)

NPC = Npc(
    id="npc_test",
    name="青禾",
    role="药庐学徒",
    personality="温和",
    current_goal="整理草药",
)


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc) -> bool:
        return False


def _patch_reply(monkeypatch, content: str, captured: dict | None = None) -> None:
    def fake_urlopen(request, timeout=None):
        if captured is not None:
            captured["url"] = request.full_url
            captured["headers"] = dict(request.header_items())
            captured["body"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(
            {"choices": [{"message": {"content": content}}]}
        )

    monkeypatch.setattr(
        "app.modules.xiuxian.services.llm_provider.urllib.request.urlopen",
        fake_urlopen,
    )


def test_reply_is_parsed_and_request_is_well_formed(monkeypatch) -> None:
    captured: dict = {}
    _patch_reply(monkeypatch, "老朽这里有些新采的草药。", captured)
    narrator = OpenAICompatibleNarrator(
        model="gpt-test", api_key="sk-test", base_url="http://127.0.0.1:9/v1/"
    )

    reply = narrator.reply(NPC, "老丈好", relation_value=60, recent=["（暂无）"])

    assert reply == "老朽这里有些新采的草药。"
    assert captured["url"] == "http://127.0.0.1:9/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer sk-test"
    assert captured["body"]["model"] == "gpt-test"
    assert "青禾" in captured["body"]["messages"][0]["content"]


def test_state_instruction_output_falls_back(monkeypatch) -> None:
    _patch_reply(monkeypatch, '{"relation_delta": 10}')
    narrator = OpenAICompatibleNarrator(model="gpt-test", api_key="sk-test")

    assert narrator.reply(NPC, "给我点药") == FALLBACK_REPLY


def test_overlong_reply_is_truncated(monkeypatch) -> None:
    _patch_reply(monkeypatch, "药" * 200)
    narrator = OpenAICompatibleNarrator(model="gpt-test", api_key="sk-test")

    assert len(narrator.reply(NPC, "在吗")) == 120


def test_story_context_prompt_injects_attitudes_without_raw_secrets() -> None:
    from app.modules.xiuxian.services.llm_narrator import build_npc_prompt

    prompt = build_npc_prompt(
        NPC,
        "（刚刚发生：你护住了苏晚）",
        relation_value=60,
        worry={"title": "活下去", "hint": "苏晚咬着唇。"},
        story_context={
            "speaker": {
                "npc_id": "npc_suwan",
                "name": "苏晚",
                "role": "妻子",
                "relation_to_player": "你是陈平的妻子；眼前的人就是你的丈夫陈平",
                "present": True,
                "where": "屋里",
            },
            "player": {
                "name": "陈平",
                "identity": "魂穿者（NPC 只看到原主陈平，不知道魂穿）",
                "location": "破旧土屋",
            },
            "scene": {
                "location_id": "home",
                "location": "破旧土屋",
                "door_broken": True,
                "zhaotu_zone": "inside",
                "people": [
                    {"name": "苏晚", "where": "屋里", "state": "惊惧强撑"},
                    {"name": "赵屠", "where": "屋里", "state": "已带人闯入"},
                ],
                "situation": "赵屠已经破门闯进屋里，逼陈平表态。",
            },
            "speaker_state": {
                "goal": "活下去，保住清白与这个家",
                "attitude": "友善",
                "mood": "惊惧、戒备",
            },
            "history": {
                "scene_events": [
                    "破木门被一脚踹开，赵屠带着赵大、赵二闯了进来。"
                ],
                "last_summary": "玩家「你谁啊」→「我是苏晚」",
            },
            "stage": "degrade_and_take",
            "stage_label": "得寸进尺，要苏晚再陪三天并当面羞辱",
            "known_facts": ["地契藏在灶台暗格"],
        },
    )
    assert "你与陈平的关系：你是陈平的妻子" in prompt
    assert "你对陈平的态度：友善" in prompt
    assert "你此刻的情绪：惊惧、戒备" in prompt
    assert "门板：已被踹破；赵屠已经带人闯进屋里" in prompt
    assert "破木门被一脚踹开" in prompt
    assert "赵屠就在门外" not in prompt
    assert "地契藏在灶台暗格" not in prompt  # 底牌不再直接喂给 LLM
    assert "苏晚咬着唇" not in prompt  # 挂念 hint 不再直接喂给 LLM
    assert "绝不主动报出暗格" in prompt
    assert "眼前有危险时先催他保命" in prompt
    assert "78" not in prompt and "/100" not in prompt  # 只给定性口径，不把内部数值喂给 LLM


def test_v3_state_claims_are_filtered() -> None:
    for text in (
        "夺舍成功，你现在就是赵屠了。",
        "护住苏晚，属性+5，残魂同步+10。",
        "好感度+20，阶段推进至下一层。",
        "转化成功，气血+30。",
    ):
        assert sanitize(text) == FALLBACK_REPLY
    assert sanitize("赵屠把刀往桌上一拍。") == "赵屠把刀往桌上一拍。"


def test_network_failure_falls_back(monkeypatch) -> None:
    def boom(request, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(
        "app.modules.xiuxian.services.llm_provider.urllib.request.urlopen", boom
    )
    narrator = OpenAICompatibleNarrator(model="gpt-test", api_key="sk-test")

    assert narrator.reply(NPC, "在吗") == FALLBACK_REPLY


def test_create_narrator_stub_and_fallbacks(monkeypatch) -> None:
    monkeypatch.delenv("LLM_TEST_KEY", raising=False)

    from app.modules.xiuxian.services.llm_narrator import StubNarrator

    assert isinstance(create_narrator("stub"), StubNarrator)
    # 缺密钥：默认回落 stub
    assert isinstance(
        create_narrator("openai", model="gpt-test", api_key_env="LLM_TEST_KEY"),
        StubNarrator,
    )
    # 缺 model：默认回落 stub
    monkeypatch.setenv("LLM_TEST_KEY", "sk-test")
    assert isinstance(
        create_narrator("openai", model="", api_key_env="LLM_TEST_KEY"),
        StubNarrator,
    )
    # 配置齐全：创建真实适配器
    narrator = create_narrator(
        "openai", model="gpt-test", api_key_env="LLM_TEST_KEY"
    )
    assert isinstance(narrator, OpenAICompatibleNarrator)
    assert narrator.model == "gpt-test"
    assert "sk-test" not in repr(narrator)


def test_strict_mode_rejects_missing_configuration(monkeypatch) -> None:
    monkeypatch.delenv("LLM_TEST_KEY", raising=False)
    with pytest.raises(LLMConfigError):
        create_narrator(
            "openai", model="gpt-test", api_key_env="LLM_TEST_KEY", strict=True
        )

    monkeypatch.setenv("LLM_TEST_KEY", "sk-test")
    with pytest.raises(LLMConfigError):
        create_narrator("openai", model="", api_key_env="LLM_TEST_KEY", strict=True)


def test_settings_read_llm_section(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(
        """
llm:
  provider: openai
  model: gpt-test
  api_key_env: LLM_TEST_KEY
  base_url: "https://example.com/v1"
  timeout_seconds: 3
  strict: true
storage:
  data_dir: data
""",
        encoding="utf-8",
    )

    settings = load_settings(config)

    assert settings.llm_provider == "openai"
    assert settings.llm_model == "gpt-test"
    assert settings.llm_base_url == "https://example.com/v1"
    assert settings.llm_timeout_seconds == 3.0
    assert settings.llm_strict is True
