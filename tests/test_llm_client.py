"""Tests for the provider-agnostic LLM client's pure helpers.

We do not hit a real model here — only the JSON-extraction logic that makes the
client robust to models wrapping output in fences or adding preamble."""

from __future__ import annotations

import json

import pytest

from findjobs.config import LLMConfig
from findjobs.llm.client import LLMClient, _extract_json


def test_extract_plain_json():
    assert _extract_json('{"a": 1}') == {"a": 1}


def test_extract_fenced_json():
    text = "```json\n{\"score\": 80, \"recommend\": true}\n```"
    assert _extract_json(text) == {"score": 80, "recommend": True}


def test_extract_fenced_json_no_lang():
    text = "```\n[1, 2, 3]\n```"
    assert _extract_json(text) == [1, 2, 3]


def test_extract_json_with_preamble():
    text = 'Here is the result:\n{"reasons": ["a", "b"]}'
    assert _extract_json(text) == {"reasons": ["a", "b"]}


def test_extract_json_array_with_trailing_text():
    text = '[{"x": 1}] hope this helps'
    assert _extract_json(text) == [{"x": 1}]


def test_extract_invalid_raises():
    with pytest.raises(json.JSONDecodeError):
        _extract_json("not json at all")


def test_client_lazy_no_network_on_construct():
    # Constructing a client must not require a key or network.
    client = LLMClient(LLMConfig(provider="openai", model="gpt-4o-mini"))
    assert client.cfg.model == "gpt-4o-mini"
    assert client._client is None  # underlying SDK not yet created


def test_resolved_api_key_priority(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-ds")
    cfg = LLMConfig(
        provider="openai",
        model="deepseek-chat",
        base_url="https://api.deepseek.com/v1",
    )
    assert cfg.resolved_api_key() == "sk-ds"
    cfg2 = LLMConfig(provider="openai", model="x", api_key="sk-explicit")
    assert cfg2.resolved_api_key() == "sk-explicit"  # explicit wins
