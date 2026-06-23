"""Generated outbound message validation tests."""

from __future__ import annotations

from findjobs.llm.validation import derive_evidence_refs, validate_generated_message
from findjobs.models import EvidenceRef, Resume


def test_safe_message_with_resume_evidence_passes():
    resume = Resume(name="me", skills=["Go", "PostgreSQL"])
    text = "我做过 Go 和 PostgreSQL 相关后端项目，想进一步沟通。"
    evidence = derive_evidence_refs(resume, text)
    result = validate_generated_message(
        text,
        resume,
        kind="greeting",
        evidence=evidence,
        max_chars=140,
    )

    assert result.ok is True


def test_phone_number_fails_closed():
    resume = Resume(name="me", skills=["Go"])
    result = validate_generated_message(
        "我做过 Go，可以加我微信 13800000000。",
        resume,
        kind="reply",
        evidence=[EvidenceRef(source="resume.skills", text="Go")],
        max_chars=240,
    )

    assert result.ok is False
    assert any("phone" in warning or "contact" in warning for warning in result.warnings)


def test_missing_evidence_fails_closed():
    result = validate_generated_message(
        "我很适合这个岗位。",
        Resume(name="me"),
        kind="greeting",
        evidence=[],
        max_chars=140,
    )

    assert result.ok is False
    assert "message has no resume evidence" in result.warnings
