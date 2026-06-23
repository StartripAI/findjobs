"""Regression tests for pipeline safety semantics."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from findjobs.config import Config, PlatformConfig
from findjobs.models import (
    ActionKind,
    Application,
    ApplicationStatus,
    ChatMessage,
    Job,
    MatchResult,
    Platform,
    Resume,
    ReviewStatus,
)
from findjobs.pipeline import Pipeline
from findjobs.platforms.base import ApplyOutcome, ApplyResult, Conversation
from findjobs.tracker import Tracker


class _FakeSession:
    async def new_page(self):
        return object()


class _FakeLLM:
    pass


def _config(*, dry_run: bool, mode: str | None = None, live_actions: bool = False) -> Config:
    run = {"dry_run": dry_run, "min_delay_seconds": 0, "max_delay_seconds": 0}
    if mode:
        run["mode"] = mode
    return Config(
        run=run,
        consent={"live_actions": live_actions},
        platforms={Platform.BOSS: PlatformConfig(enabled=True, keywords=["go"], daily_limit=10)},
    )


def _install_fake_adapter(monkeypatch, jobs: list[Job], submitted: list[str]) -> None:
    class FakeAdapter:
        supports_chat = False

        def __init__(self, resume, *, dry_run=True, llm=None, **kwargs):
            self.dry_run = dry_run

        async def ensure_login(self, page):
            return True

        async def search(self, page, keyword, *, city=None, max_pages=10):
            for job in jobs:
                yield job

        async def fetch_detail(self, page, job):
            return job

        async def apply(self, page, job, greeting):
            submitted.append(job.external_id)
            return ApplyResult(outcome=ApplyOutcome.SUBMITTED, message="ok")

    monkeypatch.setitem(__import__("findjobs.pipeline").pipeline.REGISTRY, Platform.BOSS, FakeAdapter)
    monkeypatch.setattr(
        "findjobs.pipeline.score_job",
        lambda llm, resume, job: MatchResult(score=95, recommend=True),
    )
    monkeypatch.setattr("findjobs.pipeline.write_greeting", lambda llm, resume, job: "我做过 Go，方便沟通吗")


@pytest.mark.asyncio
async def test_dry_run_records_preview_not_real_application(tmp_path, monkeypatch):
    job = Job(platform=Platform.BOSS, external_id="a1", title="Go", company="Acme")
    submitted: list[str] = []
    _install_fake_adapter(monkeypatch, [job], submitted)

    tracker = Tracker(tmp_path / "db.sqlite")
    pipeline = Pipeline(_config(dry_run=True), Resume(name="me", skills=["Go"]), tracker, _FakeLLM())
    await pipeline.run_apply(_FakeSession())

    app = tracker.get(job.key)
    assert app is not None
    assert app.status.value == "previewed"
    assert app.applied_at is None
    assert submitted == []
    reviews = tracker.list_review_actions(status=ReviewStatus.PENDING)
    assert len(reviews) == 1
    assert reviews[0].payload["greeting"] == "我做过 Go，方便沟通吗"
    assert tracker.count_applied_today() == 0


@pytest.mark.asyncio
async def test_supervised_run_requires_approval_after_previous_preview(tmp_path, monkeypatch):
    job = Job(platform=Platform.BOSS, external_id="a1", title="Go", company="Acme")
    submitted: list[str] = []
    _install_fake_adapter(monkeypatch, [job], submitted)

    tracker = Tracker(tmp_path / "db.sqlite")
    await Pipeline(_config(dry_run=True), Resume(name="me", skills=["Go"]), tracker, _FakeLLM()).run_apply(
        _FakeSession()
    )
    await Pipeline(_config(dry_run=False), Resume(name="me", skills=["Go"]), tracker, _FakeLLM()).run_apply(
        _FakeSession()
    )

    app = tracker.get(job.key)
    assert app is not None
    assert app.status == ApplicationStatus.PREVIEWED
    assert submitted == []

    pending = tracker.list_review_actions(status=ReviewStatus.PENDING)
    assert len(pending) == 1
    tracker.approve_review_action(pending[0].id)

    await Pipeline(_config(dry_run=False), Resume(name="me", skills=["Go"]), tracker, _FakeLLM()).run_apply(
        _FakeSession()
    )

    app = tracker.get(job.key)
    assert app is not None
    assert app.status == ApplicationStatus.APPLIED
    assert submitted == ["a1"]


@pytest.mark.asyncio
async def test_limit_override_is_per_run_not_existing_daily_count(tmp_path, monkeypatch):
    existing = Application(
        job=Job(platform=Platform.BOSS, external_id="old", title="Go", company="Old"),
        status=ApplicationStatus.APPLIED,
        applied_at=datetime.now(timezone.utc),
    )
    tracker = Tracker(tmp_path / "db.sqlite")
    tracker.upsert(existing)

    jobs = [
        Job(platform=Platform.BOSS, external_id="new1", title="Go", company="A"),
        Job(platform=Platform.BOSS, external_id="new2", title="Go", company="B"),
    ]
    submitted: list[str] = []
    _install_fake_adapter(monkeypatch, jobs, submitted)

    await Pipeline(
        _config(dry_run=False, mode="live", live_actions=True),
        Resume(name="me", skills=["Go"]),
        tracker,
        _FakeLLM(),
    ).run_apply(_FakeSession(), limit_override=1)

    assert submitted == ["new1"]


def test_count_applied_today_uses_configured_timezone_window(tmp_path):
    tracker = Tracker(tmp_path / "db.sqlite")
    app = Application(
        job=Job(platform=Platform.BOSS, external_id="after-midnight-cn"),
        status=ApplicationStatus.APPLIED,
        applied_at=datetime(2026, 6, 22, 16, 30, tzinfo=timezone.utc),
    )
    tracker.upsert(app)

    assert (
        tracker.count_applied_today(
            now=datetime(2026, 6, 23, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai")),
            timezone_name="Asia/Shanghai",
        )
        == 1
    )


@pytest.mark.asyncio
async def test_chat_preview_queues_review_without_sending(tmp_path, monkeypatch):
    sent: list[str] = []
    convo = Conversation(
        platform=Platform.BOSS,
        contact_id="hr1",
        contact_name="HR",
        job_title="Go",
        company="Acme",
        unread=True,
        messages=[ChatMessage(role="recruiter", text="你好")],
    )

    class FakeChatAdapter:
        supports_chat = True

        def __init__(self, resume, *, dry_run=True, llm=None, **kwargs):
            pass

        async def ensure_login(self, page):
            return True

        async def list_conversations(self, page):
            return [convo]

        async def read_conversation(self, page, item):
            return item

        async def send_message(self, page, item, text):
            sent.append(text)
            return True

    class Decision:
        reply = "Go 方向可以沟通"
        escalate = False
        reason = "safe"

    monkeypatch.setitem(__import__("findjobs.pipeline").pipeline.REGISTRY, Platform.BOSS, FakeChatAdapter)
    monkeypatch.setattr("findjobs.pipeline.draft_reply", lambda *args, **kwargs: Decision())

    tracker = Tracker(tmp_path / "db.sqlite")
    count = await Pipeline(
        _config(dry_run=True),
        Resume(name="me", skills=["Go"]),
        tracker,
        _FakeLLM(),
    ).run_chat(
        _FakeSession()
    )

    assert count == 1
    assert sent == []
    actions = tracker.list_review_actions(kind=ActionKind.CHAT_REPLY)
    assert len(actions) == 1
    assert actions[0].payload["reply"] == "Go 方向可以沟通"
