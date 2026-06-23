"""The abstract platform interface every adapter implements.

The pipeline only ever talks to this interface, so adding a new site means
writing one subclass — search, detail, apply, and (optionally) chat — without
touching anything else.

A note on robustness: recruitment sites change their markup often, and adapters
run against a live, logged-in session we cannot unit-test in CI. Every adapter
therefore (a) uses resilient, attribute-based selectors where possible, (b)
degrades gracefully — a failed detail fetch yields a partial Job rather than a
crash — and (c) reports a clear :class:`ApplyOutcome` so the pipeline can react
(e.g. stop on ``NEEDS_LOGIN`` or ``LIMIT_REACHED``).
"""

from __future__ import annotations

import abc
import enum
from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel, Field

from ..models import ChatMessage, Job, Resume
from ..models import Platform as PlatformEnum


class ApplyOutcome(str, enum.Enum):
    SUBMITTED = "submitted"            # greeting/application sent
    ALREADY_APPLIED = "already"        # we (or the user) already engaged this job
    SKIPPED = "skipped"                # adapter chose not to apply (e.g. closed)
    LIMIT_REACHED = "limit"            # platform refused: daily cap hit
    NEEDS_LOGIN = "needs_login"        # session not authenticated
    FAILED = "failed"                  # unexpected automation error


class ApplyResult(BaseModel):
    outcome: ApplyOutcome
    message: str = ""
    diagnostics: list[str] = Field(default_factory=list)
    artifact_paths: list[str] = Field(default_factory=list)
    confirmed: bool = False
    retry: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome in (ApplyOutcome.SUBMITTED, ApplyOutcome.ALREADY_APPLIED)


class SelectorProbe(BaseModel):
    name: str
    selectors: list[str] = Field(default_factory=list)
    required: bool = True


class AdapterContract(BaseModel):
    platform: PlatformEnum
    search: list[SelectorProbe] = Field(default_factory=list)
    detail: list[SelectorProbe] = Field(default_factory=list)
    apply: list[SelectorProbe] = Field(default_factory=list)
    chat: list[SelectorProbe] = Field(default_factory=list)
    login_markers: list[str] = Field(default_factory=list)
    limit_markers: list[str] = Field(default_factory=list)


class PlatformHealth(BaseModel):
    platform: PlatformEnum
    ok: bool
    selector_hits: dict[str, int] = Field(default_factory=dict)
    markers: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class AutomationDiagnostic(BaseModel):
    platform: PlatformEnum
    action: str
    message: str = ""
    artifact_paths: list[str] = Field(default_factory=list)


class Conversation(BaseModel):
    """An ongoing chat with a recruiter (primarily Boss直聘)."""

    platform: PlatformEnum
    contact_id: str                    # platform-native handle for the chat
    contact_name: str = ""
    job_title: str = ""
    company: str = ""
    job_key: str | None = None      # link back to the Job if known
    unread: bool = False
    messages: list[ChatMessage] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


class Platform(abc.ABC):
    """Base class for all platform adapters.

    Adapters receive a Playwright ``page`` for each operation (the page belongs
    to the shared persistent context, so the login cookie is already present).
    """

    #: Which platform this adapter drives.
    platform: PlatformEnum
    #: Whether this adapter supports the recruiter-chat / auto-reply flow.
    supports_chat: bool = False

    def __init__(
        self,
        resume: Resume,
        *,
        dry_run: bool = True,
        llm: Any = None,
        allow_resume_upload: bool = False,
    ):
        self.resume = resume
        self.dry_run = dry_run
        self.allow_resume_upload = allow_resume_upload
        #: Optional :class:`~findjobs.llm.client.LLMClient`. Most adapters ignore
        #: it; the generic overseas applier uses it to answer free-text form
        #: questions. Wired up by the pipeline after construction.
        self.llm = llm

    def contract(self) -> AdapterContract:
        return AdapterContract(platform=self.platform)

    # ----------------------------------------------------------------- auth
    @abc.abstractmethod
    async def ensure_login(self, page: Any, *, timeout: float = 180.0) -> bool:
        """Make sure the session is logged in.

        Implementations should navigate to the site, detect whether the user is
        already authenticated (persistent cookies), and if not, surface the
        login page / QR code and poll for up to ``timeout`` seconds while the
        user scans it with their phone. Returns ``True`` once authenticated.
        """

    # --------------------------------------------------------------- search
    @abc.abstractmethod
    async def search(
        self,
        page: Any,
        keyword: str,
        *,
        city: str | None = None,
        max_pages: int = 10,
    ) -> AsyncIterator[Job]:
        """Yield jobs matching ``keyword`` from the search-results pages."""
        raise NotImplementedError
        yield  # pragma: no cover - makes this an async generator for typing

    async def fetch_detail(self, page: Any, job: Job) -> Job:
        """Enrich ``job`` with its full description and HR info.

        Default: return the job unchanged. Adapters override when the search
        results page lacks the full description (most do).
        """
        return job

    # ---------------------------------------------------------------- apply
    @abc.abstractmethod
    async def apply(self, page: Any, job: Job, greeting: str) -> ApplyResult:
        """Send the greeting / submit the application for ``job``.

        Must honour :attr:`dry_run`: when set, do everything *except* the final
        send, and return ``ApplyOutcome.SUBMITTED`` with a "(dry-run)" message.
        """

    # ----------------------------------------------------------------- chat
    async def list_conversations(self, page: Any) -> list[Conversation]:
        """Return active recruiter conversations. Default: none."""
        return []

    async def read_conversation(self, page: Any, convo: Conversation) -> Conversation:
        """Refresh a conversation's message history. Default: unchanged."""
        return convo

    async def send_message(self, page: Any, convo: Conversation, text: str) -> bool:
        """Send ``text`` in a conversation. Default: unsupported."""
        raise NotImplementedError(f"{self.platform.display_name} 暂不支持自动回复")
