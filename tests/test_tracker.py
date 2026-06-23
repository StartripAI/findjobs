"""Tests for the SQLite tracker: dedupe, quota counting, status queries."""

from __future__ import annotations

from datetime import datetime, timezone

from findjobs.models import ActionKind, Application, ApplicationStatus, Job, Platform, ReviewStatus
from findjobs.tracker import Tracker


def _app(ext: str, status=ApplicationStatus.DISCOVERED, applied=False) -> Application:
    job = Job(platform=Platform.BOSS, external_id=ext, title="后端", company="X")
    app = Application(job=job, status=status)
    if applied:
        app.applied_at = datetime.now(timezone.utc)
    return app


def test_upsert_and_get(tmp_path):
    t = Tracker(tmp_path / "db.sqlite")
    t.upsert(_app("a1"))
    got = t.get("boss:a1")
    assert got is not None and got.job.external_id == "a1"
    assert t.seen("boss:a1") is True
    assert t.seen("boss:missing") is False
    t.close()


def test_upsert_updates_status(tmp_path):
    t = Tracker(tmp_path / "db.sqlite")
    t.upsert(_app("a1", status=ApplicationStatus.SCORED))
    t.upsert(_app("a1", status=ApplicationStatus.APPLIED, applied=True))
    got = t.get("boss:a1")
    assert got.status == ApplicationStatus.APPLIED
    # only one row despite two upserts
    assert sum(t.stats().values()) == 1
    t.close()


def test_count_applied_today(tmp_path):
    t = Tracker(tmp_path / "db.sqlite")
    t.upsert(_app("a1", status=ApplicationStatus.APPLIED, applied=True))
    t.upsert(_app("a2", status=ApplicationStatus.APPLIED, applied=True))
    t.upsert(_app("a3", status=ApplicationStatus.SKIPPED))  # not counted
    assert t.count_applied_today() == 2
    assert t.count_applied_today(Platform.BOSS) == 2
    assert t.count_applied_today(Platform.LIEPIN) == 0
    t.close()


def test_list_and_stats(tmp_path):
    t = Tracker(tmp_path / "db.sqlite")
    t.upsert(_app("a1", status=ApplicationStatus.APPLIED, applied=True))
    t.upsert(_app("a2", status=ApplicationStatus.SKIPPED))
    stats = t.stats()
    assert stats.get("applied") == 1
    assert stats.get("skipped") == 1
    applied = t.list(status=ApplicationStatus.APPLIED)
    assert len(applied) == 1 and applied[0].job.external_id == "a1"
    t.close()


def test_persistence_across_instances(tmp_path):
    db = tmp_path / "db.sqlite"
    t1 = Tracker(db)
    t1.upsert(_app("a1"))
    t1.close()
    t2 = Tracker(db)
    assert t2.seen("boss:a1") is True
    t2.close()


def test_review_action_lifecycle_persists(tmp_path):
    db = tmp_path / "db.sqlite"
    t = Tracker(db)
    action = t.enqueue_review_action(
        kind=ActionKind.APPLY,
        application_key="boss:a1",
        payload={"job_key": "boss:a1", "greeting": "hello"},
    )
    assert action.status == ReviewStatus.PENDING
    approved = t.approve_review_action(action.id)
    assert approved.status == ReviewStatus.APPROVED
    t.close()

    t2 = Tracker(db)
    got = t2.get_review_action(action.id)
    assert got is not None
    assert got.status == ReviewStatus.APPROVED
    consumed = t2.consume_review_action(
        kind=ActionKind.APPLY,
        application_key="boss:a1",
        payload_hash=got.payload_hash,
    )
    assert consumed is not None
    assert consumed.status == ReviewStatus.CONSUMED
    assert t2.consume_review_action(
        kind=ActionKind.APPLY,
        application_key="boss:a1",
        payload_hash=got.payload_hash,
    ) is None
    t2.close()


def test_audit_events_are_redacted(tmp_path):
    t = Tracker(tmp_path / "db.sqlite")
    event = t.append_audit(
        "test",
        application_key="boss:a1",
        message="stored",
        payload={"api_key": "sk-secret", "phone": "13800000000", "safe": "ok"},
    )
    assert event.payload["api_key"] == "[redacted-secret]"
    assert event.payload["phone"] == "[redacted-contact]"
    events = t.list_audit_events()
    assert len(events) == 1
    assert events[0].payload["safe"] == "ok"
    t.close()
