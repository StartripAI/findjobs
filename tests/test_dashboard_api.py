"""Local dashboard API tests."""

from __future__ import annotations

import pytest

from findjobs.models import ActionKind, Application, ApplicationStatus, Job, MatchResult, Platform
from findjobs.tracker import Tracker

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from findjobs.dashboard.app import create_app  # noqa: E402


def _config(tmp_path):
    data_dir = tmp_path / "data"
    cfg = tmp_path / "config.yaml"
    cfg.write_text(f'data_dir: "{data_dir}"\n', encoding="utf-8")
    return cfg, data_dir


def test_dashboard_summary_and_review_approve(tmp_path):
    cfg, data_dir = _config(tmp_path)
    tracker = Tracker(data_dir / "findjobs.db")
    app = Application(
        job=Job(platform=Platform.BOSS, external_id="a1", title="Go", company="Acme"),
        status=ApplicationStatus.PREVIEWED,
        match=MatchResult(score=90, recommend=True),
        greeting="我做过 Go，方便沟通吗",
    )
    tracker.upsert(app)
    tracker.enqueue_review_action(
        kind=ActionKind.APPLY,
        application_key=app.key,
        payload={"job_key": app.key, "greeting": app.greeting},
    )
    tracker.close()

    client = TestClient(create_app(cfg))
    summary = client.get("/api/summary").json()
    assert summary["pending_reviews"] == 1

    rows = client.get("/api/applications?status=previewed").json()
    assert rows[0]["key"] == app.key

    approved = client.post(f"/api/applications/{app.key}/approve").json()
    assert approved["status"] == "approved"


def test_dashboard_crm_and_preferences(tmp_path):
    cfg, data_dir = _config(tmp_path)
    tracker = Tracker(data_dir / "findjobs.db")
    app = Application(job=Job(platform=Platform.BOSS, external_id="a1"), status=ApplicationStatus.QUEUED)
    tracker.upsert(app)
    tracker.close()

    client = TestClient(create_app(cfg))
    crm = client.patch(f"/api/applications/{app.key}/crm", json={"notes": "follow up"}).json()
    assert crm["notes"] == "follow up"

    prefs = client.patch("/api/preferences", json={"notification_preset": "title-only"}).json()
    assert prefs["notification_preset"] == "title-only"
