"""Core domain models shared across the whole pipeline.

Everything that flows between the search, matching, LLM, and platform layers is
one of the Pydantic models defined here. Keeping them in a single module makes
the data contract explicit and lets platform adapters stay thin: an adapter's
only job is to translate a platform's DOM into these neutral shapes and back.
"""

from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Platform(str, enum.Enum):
    """Recruitment platforms the tool knows how to drive."""

    BOSS = "boss"          # Boss直聘  zhipin.com
    LIEPIN = "liepin"      # 猎聘      liepin.com
    JOB51 = "job51"        # 前程无忧  51job.com
    ZHILIAN = "zhilian"    # 智联招聘  zhaopin.com
    LAGOU = "lagou"        # 拉勾      lagou.com
    GENERIC = "generic"    # overseas / company career sites

    @property
    def display_name(self) -> str:
        return {
            Platform.BOSS: "Boss直聘",
            Platform.LIEPIN: "猎聘",
            Platform.JOB51: "前程无忧",
            Platform.ZHILIAN: "智联招聘",
            Platform.LAGOU: "拉勾",
            Platform.GENERIC: "海外/官网",
        }[self]


class JobType(str, enum.Enum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    INTERNSHIP = "internship"
    CONTRACT = "contract"
    CAMPUS = "campus"
    UNKNOWN = "unknown"


class ApplicationStatus(str, enum.Enum):
    """Lifecycle of a single application as tracked in the local database."""

    DISCOVERED = "discovered"      # job seen during search
    PREVIEWED = "previewed"        # dry-run preview; no external submission happened
    SCORED = "scored"              # matched/scored by the LLM
    SKIPPED = "skipped"            # filtered out (blacklist / low score / rules)
    QUEUED = "queued"             # passed filters, waiting to apply
    APPLYING = "applying"          # atomically claimed for live apply
    APPLIED = "applied"            # greeting / application submitted
    REPLIED = "replied"            # recruiter responded
    CHATTING = "chatting"          # auto-chat in progress
    ESCALATED = "escalated"        # needs human attention
    INTERVIEW = "interview"        # interview offered
    REJECTED = "rejected"          # closed / declined
    CLOSED = "closed"              # closed by user or platform
    FAILED = "failed"              # automation error while applying


class RunMode(str, enum.Enum):
    """Execution mode for actions that may affect external sites."""

    PREVIEW = "preview"                    # draft and queue only, no side effects
    ASSIST = "assist"                      # richer local review, no side effects
    SUPERVISED_LIVE = "supervised-live"    # only submit approved review actions
    LIVE = "live"                          # fully automated, explicit consent required


class ActionKind(str, enum.Enum):
    APPLY = "apply"
    CHAT_REPLY = "chat_reply"
    NOTIFY = "notify"
    RESUME_UPLOAD = "resume_upload"


class ReviewStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CONSUMED = "consumed"


class ReviewAction(BaseModel):
    """A local approval item separating generated drafts from live actions."""

    id: str
    kind: ActionKind
    status: ReviewStatus = ReviewStatus.PENDING
    application_key: str
    payload_hash: str
    payload: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    approved_at: datetime | None = None
    consumed_at: datetime | None = None


class AuditEvent(BaseModel):
    """Redacted local audit trail for draft, approval, and live side effects."""

    id: str
    kind: str
    application_key: str | None = None
    message: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utcnow)


class RetryDisposition(str, enum.Enum):
    NONE = "none"
    RETRYABLE = "retryable"
    MANUAL_REVIEW = "manual_review"
    PERMANENT = "permanent"


class RetryPolicy(BaseModel):
    application_key: str
    disposition: RetryDisposition = RetryDisposition.NONE
    attempts: int = 0
    next_retry_at: datetime | None = None
    reason: str = ""
    updated_at: datetime = Field(default_factory=_utcnow)


class ApplicationEvent(BaseModel):
    id: str
    application_key: str
    from_status: ApplicationStatus | None = None
    to_status: ApplicationStatus
    message: str = ""
    created_at: datetime = Field(default_factory=_utcnow)


class PromptRecord(BaseModel):
    id: str
    application_key: str
    task: str
    model: str | None = None
    prompt_hash: str
    output_hash: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)


class EvidenceRef(BaseModel):
    source: str
    text: str
    confidence: float = Field(default=1.0, ge=0, le=1)


class SalaryRange(BaseModel):
    """Normalised monthly salary in CNY (or the platform's native currency).

    Chinese platforms quote salary as "15-25K·14薪". We normalise to a monthly
    low/high in thousands-of-yuan and keep the raw string for display.
    """

    low: float | None = None       # monthly, in thousands (e.g. 15.0 == 15K)
    high: float | None = None
    months: float | None = None    # 13薪 / 14薪 ... annual month count
    currency: str = "CNY"
    raw: str | None = None

    @property
    def midpoint(self) -> float | None:
        if self.low is not None and self.high is not None:
            return (self.low + self.high) / 2
        return self.low or self.high

    def overlaps(self, want_low: float | None, want_high: float | None) -> bool:
        """True if this range overlaps the candidate's desired [low, high]."""
        if want_low is None and want_high is None:
            return True
        lo = self.low if self.low is not None else (self.high or 0)
        hi = self.high if self.high is not None else (self.low or float("inf"))
        wlo = want_low if want_low is not None else 0
        whi = want_high if want_high is not None else float("inf")
        return lo <= whi and hi >= wlo


class Job(BaseModel):
    """A single job opening, normalised from any platform.

    `external_id` + `platform` together uniquely identify a posting and are used
    as the dedupe key throughout the pipeline and the tracking database.
    """

    platform: Platform
    external_id: str = Field(description="Platform-native job/encrypted id")
    url: str | None = None

    title: str = ""
    company: str = ""
    company_url: str | None = None
    location: str | None = None
    salary: SalaryRange = Field(default_factory=SalaryRange)
    job_type: JobType = JobType.UNKNOWN

    experience: str | None = None      # e.g. "3-5年"
    education: str | None = None        # e.g. "本科"
    headcount: str | None = None
    tags: list[str] = Field(default_factory=list)
    description: str = ""

    # Recruiter / HR info (critical on Boss直聘 where you chat with a person).
    hr_name: str | None = None
    hr_title: str | None = None
    hr_active: str | None = None        # "在线" / "刚刚活跃" / "3日内活跃" ...

    discovered_at: datetime = Field(default_factory=_utcnow)
    raw: dict[str, Any] = Field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.platform.value}:{self.external_id}"

    def short(self) -> str:
        sal = self.salary.raw or "薪资面议"
        return f"[{self.platform.display_name}] {self.title} @ {self.company} · {sal}"


class WorkExperience(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: str = ""
    title: str = ""
    start: str | None = None
    end: str | None = None
    description: str = ""
    highlights: list[str] = Field(default_factory=list)


class Education(BaseModel):
    model_config = ConfigDict(extra="forbid")

    school: str = ""
    degree: str = ""
    major: str = ""
    start: str | None = None
    end: str | None = None


class Resume(BaseModel):
    """The candidate's résumé and identity, loaded from resume.yaml.

    This is the single source of truth the LLM uses to score matches, write
    greetings, and answer recruiter questions. Keep it factual — the tool never
    invents experience the candidate does not have.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = ""
    headline: str | None = None          # one-line positioning, e.g. "后端工程师 / Go"
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    years_experience: float | None = None

    summary: str = ""
    skills: list[str] = Field(default_factory=list)
    work: list[WorkExperience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)

    # Free-form facts the candidate wants the auto-chat to be able to answer,
    # e.g. {"期望薪资": "25-30K", "到岗时间": "一周内", "是否接受出差": "可短期出差"}.
    qa: dict[str, str] = Field(default_factory=dict)

    # Path to an image résumé (Boss直聘 lets you send a picture résumé in chat).
    image_resume_path: str | None = None
    # Path to a résumé document (PDF/DOCX) uploaded to overseas ATS forms.
    resume_file: str | None = None

    def to_prompt_block(self) -> str:
        """Compact, token-efficient text form for LLM prompts."""
        lines: list[str] = []
        if self.headline:
            lines.append(f"定位: {self.headline}")
        if self.years_experience is not None:
            lines.append(f"工作年限: {self.years_experience}年")
        if self.summary:
            lines.append(f"概述: {self.summary}")
        if self.skills:
            lines.append(f"技能: {', '.join(self.skills)}")
        for w in self.work:
            span = f"{w.start or '?'}~{w.end or '至今'}"
            lines.append(f"经历: {w.company} · {w.title} ({span})")
            if w.description:
                lines.append(f"  {w.description}")
            for h in w.highlights:
                lines.append(f"  - {h}")
        for e in self.education:
            lines.append(f"教育: {e.school} · {e.degree} · {e.major}")
        if self.projects:
            lines.append("项目: " + "; ".join(self.projects))
        return "\n".join(lines)


class MatchResult(BaseModel):
    """LLM verdict on how well a job fits the candidate."""

    score: float = Field(ge=0, le=100, description="0-100 fit score")
    recommend: bool = False
    reasons: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)

    @field_validator("score", mode="before")
    @classmethod
    def _clamp(cls, v: Any) -> float:
        """Clamp to [0, 100] *before* the bound constraints run, so a model that
        returns 105 or -3 is gracefully clamped rather than rejected."""
        try:
            v = float(v)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, min(100.0, v))


class ChatMessage(BaseModel):
    role: str          # "recruiter" | "candidate" | "system"
    text: str
    at: datetime = Field(default_factory=_utcnow)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)


class Application(BaseModel):
    """A row in the local tracker: one job we engaged with, plus its history."""

    job: Job
    status: ApplicationStatus = ApplicationStatus.DISCOVERED
    match: MatchResult | None = None
    greeting: str | None = None
    greeting_evidence: list[EvidenceRef] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)
    skip_reason: str | None = None
    messages: list[ChatMessage] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)
    crm: dict[str, Any] = Field(default_factory=dict)

    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    applied_at: datetime | None = None

    @property
    def key(self) -> str:
        return self.job.key
