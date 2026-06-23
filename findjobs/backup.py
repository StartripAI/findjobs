"""Backup and restore helpers for the local tracker database."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from .models import Application, AuditEvent, ReviewAction
from .tracker import Tracker

BackupMode = Literal["merge", "replace"]


def export_backup(tracker: Tracker, output: str | Path) -> Path:
    output_path = Path(output).expanduser()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = {
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "applications": [json.loads(app.model_dump_json()) for app in tracker.list(limit=100000)],
        "review_actions": [
            json.loads(action.model_dump_json())
            for action in tracker.list_review_actions(status=None, limit=100000)
        ],
        "audit_events": [
            json.loads(event.model_dump_json()) for event in tracker.list_audit_events(limit=100000)
        ],
    }
    output_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        output_path.chmod(0o600)
    except OSError:
        pass
    return output_path


def import_backup(tracker: Tracker, input_path: str | Path, *, mode: BackupMode = "merge") -> dict[str, int]:
    if mode not in {"merge", "replace"}:
        raise ValueError("backup import mode must be merge or replace")
    payload = json.loads(Path(input_path).expanduser().read_text(encoding="utf-8"))
    if mode == "replace":
        for table in (
            "applications",
            "review_actions",
            "audit_events",
            "application_events",
            "application_retry_policy",
            "prompt_records",
        ):
            tracker.conn.execute(f"DELETE FROM {table}")  # noqa: S608
        tracker.conn.commit()

    applications = 0
    for raw in payload.get("applications", []):
        tracker.upsert(Application.model_validate(raw))
        applications += 1

    review_actions = 0
    for raw in payload.get("review_actions", []):
        action = ReviewAction.model_validate(raw)
        tracker.conn.execute(
            """
            INSERT OR REPLACE INTO review_actions
                (id, kind, status, application_key, payload_hash, payload, reason,
                 created_at, updated_at, approved_at, consumed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                action.id,
                action.kind.value,
                action.status.value,
                action.application_key,
                action.payload_hash,
                action.model_dump_json(),
                action.reason,
                action.created_at.isoformat(),
                action.updated_at.isoformat(),
                action.approved_at.isoformat() if action.approved_at else None,
                action.consumed_at.isoformat() if action.consumed_at else None,
            ),
        )
        review_actions += 1

    audit_events = 0
    for raw in payload.get("audit_events", []):
        event = AuditEvent.model_validate(raw)
        tracker.conn.execute(
            """
            INSERT OR REPLACE INTO audit_events
                (id, kind, application_key, message, payload, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                event.id,
                event.kind,
                event.application_key,
                event.message,
                event.model_dump_json(),
                event.created_at.isoformat(),
            ),
        )
        audit_events += 1
    tracker.conn.commit()
    return {
        "applications": applications,
        "review_actions": review_actions,
        "audit_events": audit_events,
    }
