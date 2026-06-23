"""SQLite migration tests."""

from __future__ import annotations

import sqlite3

from findjobs.migrations import CURRENT_SCHEMA_VERSION
from findjobs.tracker import Tracker


def test_tracker_applies_schema_version_and_claim_columns(tmp_path):
    tracker = Tracker(tmp_path / "db.sqlite")
    version = tracker.conn.execute("PRAGMA user_version").fetchone()[0]
    columns = {
        row[1]
        for row in tracker.conn.execute("PRAGMA table_info(applications)").fetchall()
    }
    assert version == CURRENT_SCHEMA_VERSION
    assert {"claim_owner", "claimed_at", "claim_expires_at"} <= columns
    tracker.close()


def test_migration_preserves_existing_application_rows(tmp_path):
    db = tmp_path / "old.sqlite"
    conn = sqlite3.connect(db)
    conn.execute(
        """
        CREATE TABLE applications (
            key TEXT PRIMARY KEY,
            platform TEXT NOT NULL,
            status TEXT NOT NULL,
            company TEXT,
            title TEXT,
            score REAL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            applied_at TEXT,
            data TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO applications
            (key, platform, status, created_at, updated_at, data)
        VALUES ('boss:a1', 'boss', 'discovered', '2026-01-01T00:00:00+00:00',
                '2026-01-01T00:00:00+00:00',
                '{"job":{"platform":"boss","external_id":"a1"},"status":"discovered"}')
        """
    )
    conn.commit()
    conn.close()

    tracker = Tracker(db)
    assert tracker.seen("boss:a1")
    columns = {
        row[1]
        for row in tracker.conn.execute("PRAGMA table_info(applications)").fetchall()
    }
    assert "claim_owner" in columns
    tracker.close()
