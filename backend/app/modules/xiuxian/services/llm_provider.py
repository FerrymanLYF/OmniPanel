"""真实 LLM Provider：OpenAI 兼容接口适配器（默认关闭，缺密钥自动回落 Stub）。

安全与边界：
- 密钥只从环境变量读取，不写入配置、数据库、日志或响应；
- 任何异常/超时都回退 FALLBACK_REPLY，绝不让 LLM 输出影响世界状态；
- 仅使用标准库 urllib，避免为 MVP 引入额外 HTTP 依赖。
"""

from __future__ import annotations

import json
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

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_TIMEOUT_SECONDS = 10.0


class OpenAICompatibleNarrator:
    """OpenAI 兼容 Chat Completions 适配器，只返回经过滤的纯文本。"""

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
    ) -> str:
        try:
            prompt = build_npc_prompt(npc, message, relation_value, recent)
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
        except Exception:
            return FALLBACK_REPLY
        return sanitize(content)


def create_narrator(
    provider: str,
    model: str = "",
    api_key_env: str = "OPENAI_API_KEY",
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> Narrator:
    """叙事器工厂：stub 直连确定性实现；真实 provider 缺密钥时静默回落 stub。"""
    if provider == "stub":
        return StubNarrator()
    api_key = os.environ.get(api_key_env, "").strip()
    if not api_key:
        return StubNarrator()
    return OpenAICompatibleNarrator(
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
    )
