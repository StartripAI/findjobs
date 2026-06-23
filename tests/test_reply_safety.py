"""Safety tests for recruiter auto-reply decisions."""

from __future__ import annotations

from findjobs.llm.reply import draft_reply
from findjobs.models import ChatMessage, Job, Platform, Resume


class _MissingEscalateClient:
    def complete_json(self, *args, **kwargs):
        return {"reply": "可以，我的手机号是 13800000000"}


class _ShouldNotCallClient:
    def complete_json(self, *args, **kwargs):  # pragma: no cover - called only on regression
        raise AssertionError("red-flag messages should escalate before the LLM call")


def _job() -> Job:
    return Job(platform=Platform.BOSS, external_id="x", title="后端", company="Acme")


def test_missing_escalate_field_fails_closed():
    decision = draft_reply(
        _MissingEscalateClient(),
        Resume(name="me"),
        _job(),
        [ChatMessage(role="recruiter", text="方便留个手机号吗？")],
    )

    assert decision is None or decision.escalate is True


def test_interview_scheduling_escalates_before_llm():
    decision = draft_reply(
        _ShouldNotCallClient(),
        Resume(name="me"),
        _job(),
        [ChatMessage(role="recruiter", text="明天下午 3 点方便面试吗？")],
    )

    assert decision is not None
    assert decision.escalate is True
