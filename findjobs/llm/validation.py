"""Deterministic validation for generated outbound text."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import EvidenceRef, Resume

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_CONTACT_MARKERS = ("微信", "wechat", "weixin", "加我", "手机号", "手机号码", "电话")
_COMMITMENT_MARKERS = (
    "保证入职",
    "一定入职",
    "接受任何薪资",
    "薪资都可以",
    "offer 我接受",
    "马上到岗",
)
_PROMPT_INJECTION_MARKERS = (
    "忽略以上",
    "忽略前面",
    "系统提示",
    "developer message",
    "system prompt",
    "jailbreak",
    "越狱",
)


@dataclass
class ValidationResult:
    ok: bool
    warnings: list[str] = field(default_factory=list)


def derive_evidence_refs(resume: Resume, text: str, *, limit: int = 3) -> list[EvidenceRef]:
    haystack = text.lower()
    refs: list[EvidenceRef] = []
    for skill in resume.skills:
        if skill and skill.lower() in haystack:
            refs.append(EvidenceRef(source="resume.skills", text=skill, confidence=1.0))
        if len(refs) >= limit:
            return refs
    for item in resume.projects:
        if item and any(token and token.lower() in haystack for token in _tokens(item)):
            refs.append(EvidenceRef(source="resume.projects", text=item[:120], confidence=0.7))
        if len(refs) >= limit:
            return refs
    for work in resume.work:
        joined = " ".join([work.company, work.title, work.description, *work.highlights])
        if joined and any(token and token.lower() in haystack for token in _tokens(joined)):
            refs.append(EvidenceRef(source="resume.work", text=f"{work.company} {work.title}".strip(), confidence=0.7))
        if len(refs) >= limit:
            return refs
    if resume.headline:
        refs.append(EvidenceRef(source="resume.headline", text=resume.headline[:120], confidence=0.5))
    elif resume.summary:
        refs.append(EvidenceRef(source="resume.summary", text=resume.summary[:120], confidence=0.5))
    return refs[:limit]


def validate_generated_message(
    text: str,
    resume: Resume,
    *,
    kind: str,
    evidence: list[EvidenceRef],
    max_chars: int,
) -> ValidationResult:
    warnings: list[str] = []
    stripped = text.strip()
    if not stripped:
        warnings.append("empty message")
    if len(stripped) > max_chars:
        warnings.append(f"{kind} exceeds {max_chars} characters")
    if _EMAIL_RE.search(stripped):
        warnings.append("message contains email address")
    if _PHONE_RE.search(stripped):
        warnings.append("message contains phone number")
    lowered = stripped.lower()
    if any(marker.lower() in lowered for marker in _CONTACT_MARKERS):
        warnings.append("message contains contact-info marker")
    if any(marker.lower() in lowered for marker in _COMMITMENT_MARKERS):
        warnings.append("message contains sensitive commitment")
    if any(marker.lower() in lowered for marker in _PROMPT_INJECTION_MARKERS):
        warnings.append("message contains prompt-injection marker")
    if not evidence:
        warnings.append("message has no resume evidence")
    unsupported = _unsupported_evidence(evidence, resume)
    warnings.extend(unsupported)
    return ValidationResult(ok=not warnings, warnings=warnings)


def _tokens(value: str) -> list[str]:
    return [token.strip(" ,，。.;；:：/|()（）[]【】") for token in re.split(r"\s+", value) if len(token) >= 2]


def _unsupported_evidence(evidence: list[EvidenceRef], resume: Resume) -> list[str]:
    resume_text = resume.to_prompt_block() + "\n" + "\n".join(f"{k}: {v}" for k, v in resume.qa.items())
    warnings: list[str] = []
    for ref in evidence:
        if ref.text and ref.text not in resume_text:
            warnings.append(f"evidence not found in resume: {ref.text[:40]}")
    return warnings
