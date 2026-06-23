"""findjobs — AI-native auto job-application assistant.

A local-first command-line tool that searches recruitment platforms, scores
each opening against your résumé with an LLM, writes a tailored greeting, and
applies on your behalf — driving your own logged-in browser session so no
credentials ever leave your machine.

Supported platforms (Chinese): Boss直聘, 猎聘, 前程无忧 (51job), 智联招聘, 拉勾.
Supported platforms (overseas): generic company career-site applier.

The package is provider-agnostic for LLMs: any OpenAI-compatible endpoint
(通义千问 / DeepSeek / Kimi / 智谱 / OpenAI / Ollama / vLLM …) works, and
Anthropic is supported as an optional extra.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("findjobs")
except PackageNotFoundError:  # pragma: no cover - source checkout without install
    __version__ = "0.1.0"

__all__ = ["__version__"]
