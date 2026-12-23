"""真实 LLM Provider：OpenAI 兼容接口适配器（默认关闭，缺密钥按配置回落或启动失败）。

安全与边界：
- 密钥只从环境变量读取，不写入配置、数据库、日志或响应；
- 任何异常/超时都回退 FALLBACK_REPLY，绝不让 LLM 输出影响世界状态；
- 仅使用标准库 urllib，避免为 MVP 引入额外 HTTP 依赖；
- 配置真实 provider 却缺密钥/缺 model 时：默认回落 stub 并打 `stage=llm` 告警，
  `strict=true` 则直接抛 LLMConfigError 让启动失败，避免误以为在用真实模型。
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request

from app.modules.xiuxian.models.xiuxian import Npc
from app.modules.xiuxian.services.llm_narrator import (
    FALLBACK_REPLY,
    Narrator,
    StubNarrator,
    build_npc_prompt,
    sanitize,
)

logger = logging.getLogger("app.xiuxian.llm")

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_TIMEOUT_SECONDS = 10.0


class LLMConfigError(ValueError):
    """真实 provider 配置不完整（strict 模式下让启动失败）。"""


class OpenAICompatibleNarrator:
    """OpenAI 兼容 Chat Completions 适配器，只返回经过滤的纯文本。"""

    source = "llm"

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.model = model
        self._api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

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
        try:
            prompt = build_npc_prompt(
                npc, message, relation_value, recent, action_result, worry, story_context
            )
            payload = {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.7,
                "max_tokens": 200,
            }
            request = urllib.request.Request(
                f"{self.base_url}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._api_key}",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
        except Exception as error:  # noqa: BLE001 - 叙事失败一律兜底，不影响世界状态
            # 只记录异常类型，不打印请求体、密钥与模型原始输出
            logger.warning(
                "stage=llm request_failed type=%s", type(error).__name__
            )
            return FALLBACK_REPLY
        return sanitize(content)


def create_narrator(
    provider: str,
    model: str = "",
    api_key_env: str = "OPENAI_API_KEY",
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    strict: bool = False,
) -> Narrator:
    """叙事器工厂：stub 直连确定性实现；真实 provider 缺配置时按 strict 回落或抛错。"""
    if provider == "stub":
        return StubNarrator()

    api_key = os.environ.get(api_key_env, "").strip()
    if not api_key:
        if strict:
            raise LLMConfigError(
                f"provider={provider} 缺少环境变量 {api_key_env}（strict=true 拒绝回落 stub）"
            )
        logger.warning(
            "stage=llm provider_fallback provider=%s reason=missing_key env=%s",
            provider,
            api_key_env,
        )
        return StubNarrator()

    if not model.strip():
        if strict:
            raise LLMConfigError(
                f"provider={provider} 未配置 model（strict=true 拒绝回落 stub）"
            )
        logger.warning(
            "stage=llm provider_fallback provider=%s reason=missing_model", provider
        )
        return StubNarrator()

    return OpenAICompatibleNarrator(
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
    )
