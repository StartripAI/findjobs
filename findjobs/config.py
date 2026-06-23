"""Configuration loading and validation.

Two files drive a run:

* ``config.yaml``  — search keywords, filters, daily quotas, which platforms to
  run, and the LLM provider settings. Modelled by :class:`Config`.
* ``resume.yaml``  — the candidate's résumé. Modelled by :class:`~findjobs.models.Resume`.

Secrets (the LLM API key) may be placed in ``config.yaml`` but are better passed
through the environment (``FINDJOBS_LLM_API_KEY`` or the provider's own variable
such as ``OPENAI_API_KEY`` / ``DASHSCOPE_API_KEY``) so they never sit in a file.
``${VAR}`` placeholders inside the YAML are expanded from the environment.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from platformdirs import user_data_dir
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import Platform, Resume, RunMode

_ENV_RE = re.compile(r"\$\{([A-Z0-9_]+)\}")


def _expand_env(value: Any) -> Any:
    """Recursively expand ``${ENV_VAR}`` placeholders in loaded YAML."""
    if isinstance(value, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    return value


class LLMConfig(BaseModel):
    """Provider-agnostic LLM settings.

    The default targets any OpenAI-compatible endpoint via ``base_url``. Set
    ``provider: anthropic`` to use the Claude SDK instead (optional extra).

    Examples of ``base_url`` for popular Chinese providers:
      * 通义千问 (DashScope): https://dashscope.aliyuncs.com/compatible-mode/v1
      * DeepSeek:            https://api.deepseek.com/v1
      * Kimi (Moonshot):     https://api.moonshot.cn/v1
      * 智谱 GLM:            https://open.bigmodel.cn/api/paas/v4
      * Ollama (local):      http://localhost:11434/v1
    """

    model_config = ConfigDict(extra="forbid")

    provider: str = "openai"                       # "openai" (compatible) | "anthropic"
    model: str = "gpt-4o-mini"
    api_key: str | None = None                  # falls back to env (see below)
    api_key_env: str | None = None              # explicit env var name for custom endpoints
    base_url: str | None = None                 # OpenAI-compatible endpoint
    temperature: float = Field(default=0.4, ge=0, le=2)
    max_tokens: int = Field(default=1024, gt=0)
    timeout: float = Field(default=60.0, gt=0)
    # Optional separate model for cheap/bulk scoring vs. higher-quality writing.
    scoring_model: str | None = None

    def resolved_api_key(self) -> str | None:
        if self.api_key:
            return self.api_key
        if self.api_key_env:
            return os.environ.get(self.api_key_env)
        if os.environ.get("FINDJOBS_LLM_API_KEY"):
            return os.environ["FINDJOBS_LLM_API_KEY"]
        if self.provider == "anthropic":
            return os.environ.get("ANTHROPIC_API_KEY")

        host = (urlparse(self.base_url or "").hostname or "").lower()
        endpoint_env = _llm_env_for_host(host)
        if endpoint_env:
            return os.environ.get(endpoint_env)
        if _is_local_llm_host(host):
            return os.environ.get("OLLAMA_API_KEY") or "ollama"
        if not host or host.endswith("openai.com"):
            return os.environ.get("OPENAI_API_KEY")
        return None


def _llm_env_for_host(host: str) -> str | None:
    if "dashscope.aliyuncs.com" in host:
        return "DASHSCOPE_API_KEY"
    if "deepseek.com" in host:
        return "DEEPSEEK_API_KEY"
    if "moonshot.cn" in host:
        return "MOONSHOT_API_KEY"
    if "bigmodel.cn" in host or "zhipu" in host:
        return "ZHIPUAI_API_KEY"
    return None


def _is_local_llm_host(host: str) -> bool:
    return host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local")


class Filters(BaseModel):
    """Rule-based filters applied *before* the LLM ever sees a job.

    These are cheap, deterministic gates that save tokens and avoid wasting the
    daily application quota on obviously-wrong postings.
    """

    model_config = ConfigDict(extra="forbid")

    salary_min: float | None = Field(default=None, ge=0)       # monthly, in thousands (K)
    salary_max: float | None = Field(default=None, ge=0)
    cities: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)   # in title/company
    include_keywords: list[str] = Field(default_factory=list)   # require at least one
    exclude_companies: list[str] = Field(default_factory=list)
    # Skip staffing/outsourcing/中介 postings (detected by keyword heuristics).
    exclude_outsourcing: bool = True
    # Only message HR who were recently active (Boss直聘). Empty => no constraint.
    hr_active_within: list[str] = Field(
        default_factory=lambda: ["在线", "刚刚活跃", "今日活跃", "3日内活跃"]
    )
    min_match_score: float = Field(default=60.0, ge=0, le=100)  # LLM score threshold to apply

    @model_validator(mode="after")
    def _check_ranges(self) -> Filters:
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            raise ValueError("filters.salary_min must be <= filters.salary_max")
        return self


class PlatformConfig(BaseModel):
    """Per-platform run settings."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    keywords: list[str] = Field(default_factory=list)   # search terms for this platform
    cities: list[str] = Field(default_factory=list)     # platform city codes/names
    max_pages: int = Field(default=10, gt=0)
    daily_limit: int = Field(default=50, ge=0)           # applications/day on this platform


class RunConfig(BaseModel):
    """Global run behaviour."""

    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True                  # compatibility input; true maps to preview
    mode: RunMode | None = None           # preview | assist | supervised-live | live
    headless: bool = False                # show the browser so the user can watch/login
    daily_limit: int = Field(default=80, ge=0)           # global cap across all platforms
    min_delay_seconds: float = Field(default=4.0, ge=0)  # human-like pacing between actions
    max_delay_seconds: float = Field(default=11.0, ge=0)
    auto_chat: bool = True                # let the LLM reply to recruiters
    auto_chat_max_turns: int = Field(default=4, ge=0)    # turns before escalating to the human
    locale: str = "zh-CN"
    stealth: bool = False                 # opt-in automation fingerprint softening

    @model_validator(mode="after")
    def _check_delay_range(self) -> RunConfig:
        if self.min_delay_seconds > self.max_delay_seconds:
            raise ValueError("run.min_delay_seconds must be <= run.max_delay_seconds")
        return self


class ConsentConfig(BaseModel):
    """Explicit opt-ins for sensitive side effects."""

    model_config = ConfigDict(extra="forbid")

    webhook_notifications: bool = False
    resume_upload: bool = False
    stealth_mode: bool = False
    auto_chat: bool = False
    live_actions: bool = False


class Config(BaseModel):
    """Top-level configuration object (the parsed ``config.yaml``)."""

    model_config = ConfigDict(extra="forbid")

    llm: LLMConfig = Field(default_factory=LLMConfig)
    filters: Filters = Field(default_factory=Filters)
    run: RunConfig = Field(default_factory=RunConfig)
    consent: ConsentConfig = Field(default_factory=ConsentConfig)
    platforms: dict[Platform, PlatformConfig] = Field(default_factory=dict)

    # Where session state (cookies) and the tracking DB live. Defaults to the
    # per-user data dir; override for a project-local ``.findjobs`` folder.
    data_dir: str | None = None

    # Optional notification webhook (e.g. WeChat Work / Server酱) on new replies.
    notify_webhook: str | None = None
    notify_include_message: bool = False

    @property
    def resolved_data_dir(self) -> Path:
        if self.data_dir:
            p = Path(self.data_dir).expanduser()
        else:
            p = Path(user_data_dir("findjobs", appauthor=False))
        p.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            p.chmod(0o700)
        except OSError:
            pass
        return p

    @field_validator("notify_webhook")
    @classmethod
    def _validate_notify_webhook(cls, value: str | None) -> str | None:
        if value is None:
            return None
        scheme = urlparse(value).scheme
        if scheme and scheme != "https":
            raise ValueError("notify_webhook must use https://")
        return value

    def enabled_platforms(self) -> list[Platform]:
        return [p for p, cfg in self.platforms.items() if cfg.enabled]

    def platform(self, p: Platform) -> PlatformConfig:
        return self.platforms.get(p, PlatformConfig())


class ConfigError(RuntimeError):
    """Raised when config or résumé files are missing or invalid."""


def load_config(path: str | Path) -> Config:
    path = Path(path).expanduser()
    if not path.exists():
        raise ConfigError(
            f"配置文件不存在: {path}\n"
            f"请复制 config.example.yaml 为 {path.name} 后再运行 "
            f"(cp config.example.yaml {path.name})。"
        )
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw = _expand_env(raw)
    try:
        return Config.model_validate(raw)
    except Exception as exc:  # pydantic ValidationError -> friendly message
        raise ConfigError(f"配置文件解析失败 ({path}): {exc}") from exc


def load_resume(path: str | Path) -> Resume:
    path = Path(path).expanduser()
    if not path.exists():
        raise ConfigError(
            f"简历文件不存在: {path}\n"
            f"请复制 resume.example.yaml 为 {path.name} 并填写你的简历。"
        )
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        return Resume.model_validate(raw)
    except Exception as exc:
        raise ConfigError(f"简历文件解析失败 ({path}): {exc}") from exc
