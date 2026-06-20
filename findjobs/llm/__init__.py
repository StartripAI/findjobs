"""LLM layer: provider-agnostic client plus the four AI capabilities that make
findjobs *AI-native* rather than a blind submit script.

* :mod:`~findjobs.llm.matcher`       — semantic JD ↔ résumé scoring
* :mod:`~findjobs.llm.greeting`      — per-recruiter personalised 打招呼
* :mod:`~findjobs.llm.reply`         — auto-reply to recruiter messages
* :mod:`~findjobs.llm.resume_tailor` — tailored cover note / résumé bullets

All of these talk to :class:`~findjobs.llm.client.LLMClient`, which works with
any OpenAI-compatible endpoint and (optionally) Anthropic.
"""

from __future__ import annotations

from .client import LLMClient, LLMError

__all__ = ["LLMClient", "LLMError"]
