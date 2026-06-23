"""SQLite schema migrations for the local tracker database."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

CURRENT_SCHEMA_VERSION = 2


_CREATE_CORE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
    key         TEXT PRIMARY KEY,
    platform    TEXT NOT NULL,
    status      TEXT NOT NULL,
    company     TEXT,
    title       TEXT,
    score       REAL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    applied_at  TEXT,
    data        TEXT NOT NULL,
    claim_owner TEXT,
    claimed_at  TEXT,
    claim_expires_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_platform ON applications(platform);
CREATE INDEX IF NOT EXISTS idx_applications_applied_at ON applications(applied_at);

CREATE TABLE IF NOT EXISTS review_actions (
    id              TEXT PRIMARY KEY,
    kind            TEXT NOT NULL,
    status          TEXT NOT NULL,
    application_key TEXT NOT NULL,
    payload_hash    TEXT NOT NULL,
    payload         TEXT NOT NULL,
    reason          TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    approved_at     TEXT,
    consumed_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_review_actions_status ON review_actions(status);
CREATE INDEX IF NOT EXISTS idx_review_actions_app ON review_actions(application_key);
CREATE INDEX IF NOT EXISTS idx_review_actions_hash ON review_actions(kind, application_key, payload_hash);

CREATE TABLE IF NOT EXISTS audit_events (
    id              TEXT PRIMARY KEY,
    kind            TEXT NOT NULL,
    application_key TEXT,
    message         TEXT NOT NULL,
    payload         TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_events_created_at ON audit_events(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_events_app ON audit_events(application_key);

CREATE TABLE IF NOT EXISTS application_events (
    id              TEXT PRIMARY KEY,
    application_key TEXT NOT NULL,
    from_status     TEXT,
    to_status       TEXT NOT NULL,
    message         TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_application_events_app ON application_events(application_key);

CREATE TABLE IF NOT EXISTS application_retry_policy (
    application_key TEXT PRIMARY KEY,
    disposition     TEXT NOT NULL,
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_retry_at   TEXT,
    reason          TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_records (
    id              TEXT PRIMARY KEY,
    application_key TEXT NOT NULL,
    task            TEXT NOT NULL,
    model           TEXT,
    prompt_hash     TEXT NOT NULL,
    output_hash     TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prompt_records_app ON prompt_records(application_key);
"""


def apply_migrations(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(_CREATE_CORE)
    _ensure_columns(
        conn,
        "applications",
        {
            "claim_owner": "TEXT",
            "claimed_at": "TEXT",
            "claim_expires_at": "TEXT",
        },
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_applications_claim "
        "ON applications(claim_owner, claim_expires_at)"
    )
    _record_migration(conn, 1, "baseline tracker schema")
    _record_migration(conn, 2, "review audit claim retry prompt schema")
    conn.execute(f"PRAGMA user_version={CURRENT_SCHEMA_VERSION}")
    conn.commit()


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {
        str(row[1])
        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()  # noqa: S608
    }
    for name, definition in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")  # noqa: S608


def _record_migration(conn: sqlite3.Connection, version: int, name: str) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO schema_migrations (version, name, applied_at)
        VALUES (?, ?, ?)
        """,
        (version, name, datetime.now(timezone.utc).isoformat()),
    )
