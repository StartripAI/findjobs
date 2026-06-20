"""Tests for the SQLite tracker: dedupe, quota counting, status queries."""

from __future__ import annotations

from datetime import datetime, timezone

from findjobs.models import Application, ApplicationStatus, Job, Platform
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
