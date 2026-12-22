"""LLM 环境变量接入测试：优先级、非法值、叙事器选择与 .env 注入脚本。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.core.config import load_settings
from app.modules.xiuxian.services.llm_provider import (
    OpenAICompatibleNarrator,
    create_narrator,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LOAD_ENV_SCRIPT = REPO_ROOT / "scripts" / "load-env.ps1"

CONFIG_TEXT = """
llm:
  provider: stub
  model: ""
  api_key_env: OPENAI_API_KEY
  base_url: "https://yaml.example/v1"
  timeout_seconds: 7
  strict: false
storage:
  data_dir: data
"""

ENV_NAMES = (
    "OMNIPANEL_LLM_PROVIDER",
    "OMNIPANEL_LLM_MODEL",
    "OMNIPANEL_LLM_API_KEY_ENV",
    "OPENAI_MODEL",
    "OPENAI_BASE_URL",
    "OMNIPANEL_LLM_BASE_URL",
    "OPENAI_TIMEOUT_SECONDS",
    "OMNIPANEL_LLM_TIMEOUT_SECONDS",
    "OPENAI_API_KEY",
)


@pytest.fixture(autouse=True)
def _clean_llm_env(monkeypatch) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def _write_config(tmp_path: Path) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG_TEXT, encoding="utf-8")
    return path


def test_env_overrides_yaml_for_llm(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OMNIPANEL_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-from-env")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://env.example/v1")
    monkeypatch.setenv("OPENAI_TIMEOUT_SECONDS", "3.5")

    settings = load_settings(_write_config(tmp_path))

    assert settings.llm_provider == "openai"
    assert settings.llm_model == "gpt-from-env"
    assert settings.llm_base_url == "https://env.example/v1"
    assert settings.llm_timeout_seconds == 3.5


def test_empty_env_falls_back_to_yaml(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPENAI_MODEL", "")
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    monkeypatch.setenv("OPENAI_TIMEOUT_SECONDS", "")

    settings = load_settings(_write_config(tmp_path))

    assert settings.llm_provider == "stub"
    assert settings.llm_model == ""
    assert settings.llm_base_url == "https://yaml.example/v1"
    assert settings.llm_timeout_seconds == 7.0


def test_invalid_timeout_raises_clear_error(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPENAI_TIMEOUT_SECONDS", "abc")

    with pytest.raises(ValueError, match="OPENAI_TIMEOUT_SECONDS"):
        load_settings(_write_config(tmp_path))


def test_env_drives_narrator_selection(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OMNIPANEL_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-from-env")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://env.example/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")

    settings = load_settings(_write_config(tmp_path))
    narrator = create_narrator(
        provider=settings.llm_provider,
        model=settings.llm_model,
        api_key_env=settings.llm_api_key_env,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout_seconds,
        strict=settings.llm_strict,
    )

    assert isinstance(narrator, OpenAICompatibleNarrator)
    assert narrator.model == "gpt-from-env"
    assert narrator.base_url == "https://env.example/v1"
    assert "sk-test-not-real" not in repr(narrator)


def test_load_env_script_masks_and_injects(tmp_path: Path) -> None:
    pwsh = shutil.which("pwsh") or shutil.which("powershell")
    if pwsh is None:
        pytest.skip("当前环境没有 PowerShell，跳过脚本验证")

    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "# 注释行不加载",
                "OPENAI_MODEL=from-env-file",
                "OPENAI_API_KEY=sk-secret-value",
                "OMNIPANEL_LLM_API_KEY_ENV=DEEPSEEK_API_KEY",
                'QUOTED="a b"',
                "INLINE=value # 行尾注释",
                "",
            ]
        ),
        encoding="utf-8",
    )

    preview = subprocess.run(
        [
            pwsh,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(LOAD_ENV_SCRIPT),
            "-Path",
            str(env_file),
            "-Print",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert preview.returncode == 0, preview.stderr
    assert "OPENAI_MODEL=from-env-file" in preview.stdout
    assert "***" in preview.stdout
    assert "sk-secret-value" not in preview.stdout
    # 变量名本身不是密钥，不应被脱敏
    assert "OMNIPANEL_LLM_API_KEY_ENV=DEEPSEEK_API_KEY" in preview.stdout

    inject = subprocess.run(
        [
            pwsh,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            f"& '{LOAD_ENV_SCRIPT}' -Path '{env_file}'; "
            "Write-Output $env:OPENAI_MODEL; "
            "Write-Output $env:QUOTED; "
            "Write-Output $env:INLINE",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert inject.returncode == 0, inject.stderr
    lines = [line.strip() for line in inject.stdout.splitlines() if line.strip()]
    assert lines[-3:] == ["from-env-file", "a b", "value"]


def test_empty_value_inherits_existing_env(tmp_path: Path) -> None:
    """密钥可只存系统环境变量：.env 留空时脚本应从已有环境变量注入到进程。"""
    pwsh = shutil.which("pwsh") or shutil.which("powershell")
    if pwsh is None:
        pytest.skip("当前环境没有 PowerShell，跳过脚本验证")

    env_file = tmp_path / ".env"
    env_file.write_text("OMNIPANEL_TEST_INHERIT=\n", encoding="utf-8")

    result = subprocess.run(
        [
            pwsh,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            "$env:OMNIPANEL_TEST_INHERIT='from-system'; "
            f"& '{LOAD_ENV_SCRIPT}' -Path '{env_file}'; "
            "Write-Output $env:OMNIPANEL_TEST_INHERIT",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "from-system"
