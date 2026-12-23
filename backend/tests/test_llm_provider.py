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
            "stage_label": "收了钱仍不收手，要苏晚陪夜抵利息",
            "pressure": "赵屠把欠条拍在桌上。",
            "location": "破旧土屋",
            "suwan_trust": 78,
            "suwan_fear": 65,
            "suwan_suspicion": 10,
            "shibo_stance": "sympathy",
            "soul_sync": 55,
            "known_facts": ["地契藏在灶台暗格"],
            "speaking_npc": "npc_suwan",
        },
    )
    assert "苏晚当前态度：对陈平信任较深，不安，未起疑" in prompt
    assert "石伯当前立场：同情陈家" in prompt
    assert "残魂低语" in prompt
    assert "地契藏在灶台暗格" not in prompt  # 底牌不再直接喂给 LLM
    assert "绝不主动报出暗格" in prompt
    assert "眼前有危险时先催他保命" in prompt
    assert "78" not in prompt  # 只给定性口径，不把内部数值直接喂给 LLM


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
