"""Atomic claim/release behavior for tracker rows."""

from __future__ import annotations

from findjobs.models import (
    Application,
    ApplicationStatus,
    Job,
    Platform,
    RetryDisposition,
    RetryPolicy,
)
from findjobs.tracker import Tracker


def test_claim_and_release_application(tmp_path):
    tracker = Tracker(tmp_path / "db.sqlite")
    app = Application(
        job=Job(platform=Platform.BOSS, external_id="a1"),
        status=ApplicationStatus.PREVIEWED,
    )
    tracker.upsert(app)

    claimed = tracker.claim_application(app.key, owner="worker-1")
    assert claimed is not None
    assert claimed.status == ApplicationStatus.APPLYING
    assert tracker.claim_application(app.key, owner="worker-2") is None

    released = tracker.release_claim(
        app.key,
        owner="worker-1",
        to_status=ApplicationStatus.APPLIED,
        message="submitted",
    )
    assert released.status == ApplicationStatus.APPLIED
    assert released.applied_at is not None
    events = tracker.list_application_events(app.key)
    assert [event.to_status for event in events] == [
        ApplicationStatus.APPLIED,
        ApplicationStatus.APPLYING,
    ]
    tracker.close()


def test_retry_policy_roundtrip(tmp_path):
    tracker = Tracker(tmp_path / "db.sqlite")
    tracker.set_retry_policy(
        RetryPolicy(
            application_key="boss:a1",
            disposition=RetryDisposition.RETRYABLE,
            attempts=2,
            reason="temporary failure",
        )
    )
    got = tracker.get_retry_policy("boss:a1")
    assert got is not None
    assert got.disposition == RetryDisposition.RETRYABLE
    assert got.attempts == 2
    tracker.close()
