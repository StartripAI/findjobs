"""Typed LLM output parsing tests."""

from __future__ import annotations

import pytest

from findjobs.config import LLMConfig
from findjobs.llm.client import LLMClient, LLMError
from findjobs.llm.schemas import ReplyOutput


class _Client(LLMClient):
    def __init__(self, value):
        super().__init__(LLMConfig(api_key="sk-test"))
        self.value = value

    def complete_json(self, *args, **kwargs):
        return self.value


def test_complete_model_validates_schema():
    result = _Client({"reply": "可以", "escalate": False}).complete_model(
        ReplyOutput,
        "system",
        "user",
    )

    assert result.reply == "可以"
    assert result.escalate is False


def test_complete_model_rejects_schema_invalid_json():
    with pytest.raises(LLMError):
        _Client({"reply": "missing escalate"}).complete_model(ReplyOutput, "system", "user")
