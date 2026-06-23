"""Tests for config / résumé loading, env expansion, and defaults."""

from __future__ import annotations

import pytest

from findjobs.config import ConfigError, load_config, load_resume
from findjobs.models import Platform
from findjobs.templates import CONFIG_TEMPLATE, RESUME_TEMPLATE


def test_load_example_templates(tmp_path):
    cfg_path = tmp_path / "config.yaml"
    res_path = tmp_path / "resume.yaml"
    cfg_path.write_text(CONFIG_TEMPLATE, encoding="utf-8")
    res_path.write_text(RESUME_TEMPLATE, encoding="utf-8")

    config = load_config(cfg_path)
    resume = load_resume(res_path)

    assert Platform.BOSS in config.enabled_platforms()
    assert config.platform(Platform.BOSS).keywords
    assert config.run.dry_run is True  # templates ship safe-by-default
    assert resume.name
    assert resume.skills


def test_env_expansion(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_SECRET_KEY", "sk-test-123")
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "llm:\n  provider: openai\n  model: gpt-4o-mini\n  api_key: ${MY_SECRET_KEY}\n",
        encoding="utf-8",
    )
    config = load_config(cfg)
    assert config.llm.api_key == "sk-test-123"


def test_resolved_api_key_from_env(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-dashscope")
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "llm:\n"
        "  provider: openai\n"
        "  model: qwen-plus\n"
        "  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1\n",
        encoding="utf-8",
    )
    config = load_config(cfg)
    assert config.llm.resolved_api_key() == "sk-dashscope"


def test_provider_key_resolution_uses_base_url_specific_env(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-open")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-dash")
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "llm:\n"
        "  provider: openai\n"
        "  model: qwen-plus\n"
        "  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1\n",
        encoding="utf-8",
    )

    assert load_config(cfg).llm.resolved_api_key() == "sk-dash"


def test_unknown_config_keys_raise(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("run:\n  daily_limt: 1\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        load_config(cfg)


def test_unknown_top_level_config_keys_raise(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("not_a_real_section: true\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        load_config(cfg)


def test_invalid_safety_numbers_raise(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("run:\n  min_delay_seconds: 10\n  max_delay_seconds: 1\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        load_config(cfg)


def test_missing_config_raises():
    with pytest.raises(ConfigError):
        load_config("/nonexistent/path/config.yaml")


def test_invalid_yaml_raises(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text("llm:\n  temperature: not-a-number\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)


def test_defaults_when_empty(tmp_path):
    empty = tmp_path / "config.yaml"
    empty.write_text("", encoding="utf-8")
    config = load_config(empty)
    assert config.run.dry_run is True
    assert config.run.mode is None
    assert config.filters.exclude_outsourcing is True
    assert config.enabled_platforms() == []


def test_run_mode_and_consent_load(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "run:\n"
        "  mode: supervised-live\n"
        "consent:\n"
        "  live_actions: true\n"
        "  resume_upload: true\n",
        encoding="utf-8",
    )
    config = load_config(cfg)
    assert config.run.mode.value == "supervised-live"
    assert config.consent.live_actions is True
    assert config.consent.resume_upload is True


def test_data_dir_override(tmp_path):
    cfg = tmp_path / "config.yaml"
    target = tmp_path / "mydata"
    cfg.write_text(f'data_dir: "{target}"\n', encoding="utf-8")
    config = load_config(cfg)
    assert config.resolved_data_dir == target
    assert target.exists()
