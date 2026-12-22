"""加载 py-scaffold-kit 生成的 config.yaml，提供应用配置。

应用只读 os.environ，不直接解析 .env；backend/.env 由 scripts/load-env.ps1 注入启动进程。
优先级：环境变量 > config.yaml > 代码默认值。

可用环境变量：
- OMNIPANEL_HOST / OMNIPANEL_PORT：监听地址与端口
- OMNIPANEL_DATA_DIR：数据目录（世界库与面板 JSON）
- OMNIPANEL_RATE_LIMIT_ENABLED / OMNIPANEL_RATE_LIMIT_REQUESTS：限流开关与上限
- OMNIPANEL_LLM_PROVIDER：显式启用开关（stub / openai）
- OPENAI_MODEL（或 OMNIPANEL_LLM_MODEL）：模型名称
- OPENAI_BASE_URL（或 OMNIPANEL_LLM_BASE_URL）：OpenAI 兼容接口地址
- OPENAI_TIMEOUT_SECONDS（或 OMNIPANEL_LLM_TIMEOUT_SECONDS）：请求超时
- OPENAI_API_KEY 由 llm.api_key_env 指定，仅在 llm_provider 中按变量名读取
- OMNIPANEL_LLM_STRICT：真实 LLM 缺密钥/缺 model 时是否启动失败
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else None


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as error:
        raise ValueError(f"环境变量 {name} 必须是数字，当前值：{raw}") from error


class Settings(BaseModel):
    app_name: str = "OmniPanel"
    version: str = "1.0.0"
    environment: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000
    data_dir: Path = BACKEND_ROOT / "data"
    llm_provider: str = "stub"
    llm_model: str = ""
    llm_api_key_env: str = "OPENAI_API_KEY"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_timeout_seconds: float = 10.0
    llm_strict: bool = False
    tick_interval_seconds: int = 30
    tick_enabled: bool = True
    event_retention_days: int = 7
    event_retention_max: int = 5000
    rate_limit_enabled: bool = True
    rate_limit_requests: int = 120
    rate_limit_window_seconds: int = 60

    @property
    def definitions_path(self) -> Path:
        return self.data_dir / "panel_definitions.json"

    @property
    def instances_path(self) -> Path:
        return self.data_dir / "panel_instances.json"

    @property
    def world_db_path(self) -> Path:
        return self.data_dir / "world.db"


def load_settings(config_path: Path | None = None) -> Settings:
    """读取 YAML 配置；data_dir 相对路径按 backend 根目录解析。"""
    path = config_path or BACKEND_ROOT / "config.yaml"
    raw: dict = {}
    if path.exists():
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    app_section = raw.get("app", {})
    server_section = raw.get("server", {})
    storage_section = raw.get("storage", {})
    llm_section = raw.get("llm", {})
    xiuxian_section = raw.get("xiuxian", {})

    data_dir = Path(_env("OMNIPANEL_DATA_DIR") or storage_section.get("data_dir", "data"))
    if not data_dir.is_absolute():
        data_dir = BACKEND_ROOT / data_dir

    return Settings(
        app_name=app_section.get("name", "OmniPanel"),
        version=str(app_section.get("version", "1.0.0")),
        environment=app_section.get("environment", "development"),
        host=_env("OMNIPANEL_HOST") or server_section.get("host", "0.0.0.0"),
        port=int(_env("OMNIPANEL_PORT") or server_section.get("port", 8000)),
        data_dir=data_dir,
        llm_provider=str(
            _env("OMNIPANEL_LLM_PROVIDER") or llm_section.get("provider", "stub")
        ),
        llm_model=str(
            _env("OPENAI_MODEL")
            or _env("OMNIPANEL_LLM_MODEL")
            or llm_section.get("model", "")
        ),
        llm_api_key_env=str(
            _env("OMNIPANEL_LLM_API_KEY_ENV")
            or llm_section.get("api_key_env", "OPENAI_API_KEY")
        ),
        llm_base_url=str(
            _env("OPENAI_BASE_URL")
            or _env("OMNIPANEL_LLM_BASE_URL")
            or llm_section.get("base_url", "https://api.openai.com/v1")
        ),
        llm_timeout_seconds=_env_float(
            "OPENAI_TIMEOUT_SECONDS",
            _env_float(
                "OMNIPANEL_LLM_TIMEOUT_SECONDS",
                float(llm_section.get("timeout_seconds", 10.0)),
            ),
        ),
        llm_strict=_env_bool(
            "OMNIPANEL_LLM_STRICT", bool(llm_section.get("strict", False))
        ),
        tick_interval_seconds=int(xiuxian_section.get("tick_interval_seconds", 30)),
        tick_enabled=bool(xiuxian_section.get("tick_enabled", True)),
        event_retention_days=int(xiuxian_section.get("event_retention_days", 7)),
        event_retention_max=int(xiuxian_section.get("event_retention_max", 5000)),
        rate_limit_enabled=_env_bool(
            "OMNIPANEL_RATE_LIMIT_ENABLED",
            bool(xiuxian_section.get("rate_limit_enabled", True)),
        ),
        rate_limit_requests=int(
            _env("OMNIPANEL_RATE_LIMIT_REQUESTS")
            or xiuxian_section.get("rate_limit_requests", 120)
        ),
        rate_limit_window_seconds=int(
            xiuxian_section.get("rate_limit_window_seconds", 60)
        ),
    )
