"""Backup and restore tests."""

from __future__ import annotations

from findjobs.backup import export_backup, import_backup
from findjobs.models import ActionKind, Application, ApplicationStatus, Job, Platform
from findjobs.tracker import Tracker


def test_backup_export_import_roundtrip(tmp_path):
    source = Tracker(tmp_path / "source.sqlite")
    app = Application(
        job=Job(platform=Platform.BOSS, external_id="a1", title="Go"),
        status=ApplicationStatus.PREVIEWED,
    )
    source.upsert(app)
    source.enqueue_review_action(
        kind=ActionKind.APPLY,
        application_key=app.key,
        payload={"job_key": app.key, "greeting": "hello"},
    )
    source.append_audit("test", application_key=app.key, message="ok", payload={"safe": "yes"})
    backup_path = export_backup(source, tmp_path / "backup.json")
    source.close()

    target = Tracker(tmp_path / "target.sqlite")
    counts = import_backup(target, backup_path, mode="replace")

    assert counts == {"applications": 1, "review_actions": 1, "audit_events": 2}
    assert target.get(app.key) is not None
    assert len(target.list_review_actions(status=None)) == 1
    assert len(target.list_audit_events()) == 2
    target.close()
