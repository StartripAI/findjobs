"""Typed LLM output contracts."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..models import EvidenceRef


class MatchOutput(BaseModel):
    score: float = Field(ge=0, le=100)
    recommend: bool = False
    reasons: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)


class GreetingOutput(BaseModel):
    text: str
    evidence: list[EvidenceRef] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)


class ReplyOutput(BaseModel):
    reply: str
    escalate: bool
    reason: str = ""
    evidence: list[EvidenceRef] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)


class FormAnswerOutput(BaseModel):
    text: str
    evidence: list[EvidenceRef] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
