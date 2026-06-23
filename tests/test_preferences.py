"""Dashboard preference persistence tests."""

from __future__ import annotations

from findjobs.preferences import Preferences, load_preferences, save_preferences


def test_preferences_roundtrip(tmp_path):
    prefs = Preferences(default_statuses=["queued"], min_score=80, notification_preset="title-only")
    save_preferences(tmp_path, prefs)

    loaded = load_preferences(tmp_path)
    assert loaded.default_statuses == ["queued"]
    assert loaded.min_score == 80
    assert loaded.notification_preset == "title-only"
