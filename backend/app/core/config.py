"""加载 py-scaffold-kit 生成的 config.yaml，提供应用配置。"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel

BACKEND_ROOT = Path(__file__).resolve().parents[2]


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

    data_dir = Path(storage_section.get("data_dir", "data"))
    if not data_dir.is_absolute():
        data_dir = BACKEND_ROOT / data_dir

    return Settings(
        app_name=app_section.get("name", "OmniPanel"),
        version=str(app_section.get("version", "1.0.0")),
        environment=app_section.get("environment", "development"),
        host=server_section.get("host", "0.0.0.0"),
        port=int(server_section.get("port", 8000)),
        data_dir=data_dir,
        llm_provider=str(llm_section.get("provider", "stub")),
        llm_model=str(llm_section.get("model", "")),
        llm_api_key_env=str(llm_section.get("api_key_env", "OPENAI_API_KEY")),
        tick_interval_seconds=int(xiuxian_section.get("tick_interval_seconds", 30)),
        tick_enabled=bool(xiuxian_section.get("tick_enabled", True)),
        event_retention_days=int(xiuxian_section.get("event_retention_days", 7)),
        event_retention_max=int(xiuxian_section.get("event_retention_max", 5000)),
        rate_limit_enabled=bool(xiuxian_section.get("rate_limit_enabled", True)),
        rate_limit_requests=int(xiuxian_section.get("rate_limit_requests", 120)),
        rate_limit_window_seconds=int(
            xiuxian_section.get("rate_limit_window_seconds", 60)
        ),
    )
