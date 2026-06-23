"""Provider-agnostic LLM client.

The whole point of findjobs is that *you* bring your own model. Almost every
Chinese LLM provider (通义千问/DashScope, DeepSeek, Kimi/Moonshot, 智谱/GLM,
百川, MiniMax …) exposes an OpenAI-compatible Chat Completions endpoint, so the
default backend is the ``openai`` SDK pointed at a configurable ``base_url``.
Anthropic is supported as an optional second backend.

Only two methods matter to the rest of the codebase:

* :meth:`LLMClient.complete`      — free-form text out.
* :meth:`LLMClient.complete_json` — a JSON object validated against a schema,
  with one automatic repair retry if the model returns malformed JSON.
"""

from __future__ import annotations

import json
import logging
from typing import Any, TypeVar
from urllib.parse import urlparse

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ..config import LLMConfig

logger = logging.getLogger("findjobs.llm")
T = TypeVar("T")


class LLMError(RuntimeError):
    """Raised when the model cannot be reached or returns unusable output."""


def _extract_json(text: str) -> Any:
    """Best-effort JSON extraction from a model response.

    Handles the common cases of models wrapping JSON in ``` fences or adding a
    sentence of preamble before the object.
    """
    text = text.strip()
    if text.startswith("```"):
        # strip a ```json ... ``` fence
        inner = text.split("```", 2)
        if len(inner) >= 2:
            body = inner[1]
            if body.lstrip().lower().startswith("json"):
                body = body.lstrip()[4:]
            text = body.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Fall back to the outermost balanced span. Try the candidate whose
        # opener appears first so an array `[{...}]` is not mistaken for the
        # inner object `{...}`.
        candidates: list[tuple[int, str]] = []
        for opener, closer in (("{", "}"), ("[", "]")):
            start = text.find(opener)
            end = text.rfind(closer)
            if start != -1 and end > start:
                candidates.append((start, text[start : end + 1]))
        for _, span in sorted(candidates, key=lambda c: c[0]):
            try:
                return json.loads(span)
            except json.JSONDecodeError:
                continue
        raise


class LLMClient:
    """Thin wrapper over the configured chat model.

    Construction is lazy: the underlying SDK client is created on first use so
    that importing findjobs never requires network access or a configured key.
    """

    def __init__(self, cfg: LLMConfig):
        self.cfg = cfg
        self._client: Any = None
        self._anthropic: Any = None

    # ------------------------------------------------------------------ setup
    def _ensure_client(self) -> None:
        if self.cfg.provider == "anthropic":
            if self._anthropic is None:
                try:
                    import anthropic  # type: ignore
                except ImportError as exc:  # pragma: no cover - optional dep
                    raise LLMError(
                        "使用 anthropic provider 需要安装额外依赖: "
                        "pip install 'findjobs[anthropic]'"
                    ) from exc
                key = self.cfg.resolved_api_key()
                if not key:
                    raise LLMError("未配置 LLM API key（设置 llm.api_key 或 ANTHROPIC_API_KEY）")
                self._anthropic = anthropic.Anthropic(api_key=key, timeout=self.cfg.timeout)
            return

        if self._client is None:
            try:
                from openai import OpenAI  # type: ignore
            except ImportError as exc:  # pragma: no cover - core dep
                raise LLMError("缺少 openai 依赖: pip install openai") from exc
            key = self.cfg.resolved_api_key()
            if not key:
                raise LLMError(
                    "未配置 LLM API key。请设置 config.yaml 的 llm.api_key，"
                    "或导出环境变量（如 OPENAI_API_KEY / DASHSCOPE_API_KEY / DEEPSEEK_API_KEY）。"
                )
            if self.cfg.base_url and not _safe_llm_base_url(self.cfg.base_url):
                raise LLMError("LLM base_url 必须使用 HTTPS（本机 localhost/127.0.0.1 除外）")
            self._client = OpenAI(
                api_key=key,
                base_url=self.cfg.base_url or None,
                timeout=self.cfg.timeout,
            )

    # --------------------------------------------------------------- requests
    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        retry=retry_if_exception_type(LLMError),
    )
    def _chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        self._ensure_client()
        mdl = model or self.cfg.model
        temp = self.cfg.temperature if temperature is None else temperature
        mt = max_tokens or self.cfg.max_tokens

        try:
            if self.cfg.provider == "anthropic":
                system = "\n".join(m["content"] for m in messages if m["role"] == "system")
                convo = [m for m in messages if m["role"] != "system"]
                resp = self._anthropic.messages.create(
                    model=mdl,
                    system=system or None,
                    messages=[{"role": m["role"], "content": m["content"]} for m in convo],
                    temperature=temp,
                    max_tokens=mt,
                )
                return "".join(
                    block.text for block in resp.content if getattr(block, "type", "") == "text"
                ).strip()

            resp = self._client.chat.completions.create(
                model=mdl,
                messages=messages,
                temperature=temp,
                max_tokens=mt,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception as exc:  # noqa: BLE001 - normalise SDK errors
            raise LLMError(f"LLM 请求失败: {exc}") from exc

    # ----------------------------------------------------------------- public
    def complete(
        self,
        system: str,
        user: str,
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """Return free-form model text for a system + user prompt."""
        return self._chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    def complete_json(
        self,
        system: str,
        user: str,
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Any:
        """Return a parsed JSON value, repairing one malformed response.

        The system prompt should instruct the model to output JSON only; we add
        a reinforcing instruction and, on parse failure, ask the model to fix
        its own output before giving up.
        """
        sys2 = system + "\n\n只输出 JSON，不要包含任何解释或 markdown 代码块。"
        text = self._chat(
            [
                {"role": "system", "content": sys2},
                {"role": "user", "content": user},
            ],
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        try:
            return _extract_json(text)
        except json.JSONDecodeError:
            repair = self._chat(
                [
                    {"role": "system", "content": "你是 JSON 修复器。把输入修正为合法 JSON，只输出 JSON。"},
                    {"role": "user", "content": text},
                ],
                model=model,
                temperature=0,
                max_tokens=max_tokens,
            )
            try:
                return _extract_json(repair)
            except json.JSONDecodeError as exc:
                raise LLMError("模型未返回合法 JSON") from exc

    def complete_model(
        self,
        schema: type[T],
        system: str,
        user: str,
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> T:
        data = self.complete_json(
            system,
            user,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        try:
            return schema.model_validate(data)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            raise LLMError(f"模型返回 JSON 不符合结构: {exc}") from exc


def _safe_llm_base_url(base_url: str) -> bool:
    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https":
        return True
    return parsed.scheme == "http" and host in {"localhost", "127.0.0.1", "::1"}
