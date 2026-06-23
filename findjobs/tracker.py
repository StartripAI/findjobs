"""Local SQLite tracking of every job the tool engages with.

The tracker is the memory of findjobs: it dedupes (never greet the same posting
twice), enforces daily quotas (count today's submissions), and gives the user a
queryable history of what was applied to, skipped, or is mid-conversation. It is
local-first — a single ``findjobs.db`` file under the data directory — and stores
the full :class:`~findjobs.models.Application` as JSON alongside a few indexed
columns for fast filtering.
"""

from __future__ import annotations

import builtins
import sqlite3
import uuid
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .migrations import apply_migrations
from .models import (
    ActionKind,
    Application,
    ApplicationEvent,
    ApplicationStatus,
    AuditEvent,
    Platform,
    PromptRecord,
    RetryDisposition,
    RetryPolicy,
    ReviewAction,
    ReviewStatus,
)
from .safety import redact_payload, review_payload_hash
from .state import CLAIMABLE_STATUSES, validate_transition

_SCHEMA = """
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
    data        TEXT NOT NULL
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
"""

# Statuses that count as "we actually submitted something today" for quotas.
_APPLIED_STATUSES = (
    ApplicationStatus.APPLIED.value,
    ApplicationStatus.REPLIED.value,
    ApplicationStatus.CHATTING.value,
    ApplicationStatus.ESCALATED.value,
    ApplicationStatus.INTERVIEW.value,
)


class Tracker:
    """Thin synchronous wrapper around the SQLite store."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        apply_migrations(self.conn)
        try:
            self.db_path.chmod(0o600)
        except OSError:
            pass

    # ------------------------------------------------------------------ reads
    def get(self, key: str) -> Application | None:
        row = self.conn.execute(
            "SELECT data FROM applications WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        return Application.model_validate_json(row["data"])

    def seen(self, key: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM applications WHERE key = ?", (key,)
        ).fetchone()
        return row is not None

    def count_applied_today(
        self,
        platform: Platform | None = None,
        *,
        now: datetime | None = None,
        timezone_name: str = "Asia/Shanghai",
    ) -> int:
        tz = ZoneInfo(timezone_name)
        current = now.astimezone(tz) if now else datetime.now(tz)
        start_local = datetime.combine(current.date(), time.min, tzinfo=tz)
        end_local = datetime.combine(current.date(), time.max, tzinfo=tz)
        start_utc = start_local.astimezone(timezone.utc).isoformat()
        end_utc = end_local.astimezone(timezone.utc).isoformat()
        placeholders = ",".join("?" for _ in _APPLIED_STATUSES)
        sql = (
            f"SELECT COUNT(*) AS n FROM applications "
            f"WHERE status IN ({placeholders}) AND applied_at >= ? AND applied_at <= ?"
        )
        params: builtins.list[object] = [*_APPLIED_STATUSES, start_utc, end_utc]
        if platform is not None:
            sql += " AND platform = ?"
            params.append(platform.value)
        row = self.conn.execute(sql, params).fetchone()
        return int(row["n"]) if row else 0

    def list(
        self,
        status: ApplicationStatus | None = None,
        platform: Platform | None = None,
        limit: int = 100,
    ) -> builtins.list[Application]:
        sql = "SELECT data FROM applications"
        clauses: builtins.list[str] = []
        params: builtins.list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if platform is not None:
            clauses.append("platform = ?")
            params.append(platform.value)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        return [Application.model_validate_json(r["data"]) for r in rows]

    def stats(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT status, COUNT(*) AS n FROM applications GROUP BY status"
        ).fetchall()
        return {r["status"]: int(r["n"]) for r in rows}

    def conversations_needing_reply(self) -> builtins.list[Application]:
        """Applications where the recruiter replied and it is our move."""
        return self.list(status=ApplicationStatus.REPLIED, limit=200) + self.list(
            status=ApplicationStatus.CHATTING, limit=200
        )

    def get_review_action(self, action_id: str) -> ReviewAction | None:
        row = self.conn.execute(
            "SELECT * FROM review_actions WHERE id = ?", (action_id,)
        ).fetchone()
        return self._review_from_row(row) if row else None

    def list_review_actions(
        self,
        *,
        status: ReviewStatus | None = None,
        kind: ActionKind | None = None,
        limit: int = 100,
    ) -> builtins.list[ReviewAction]:
        sql = "SELECT * FROM review_actions"
        clauses: builtins.list[str] = []
        params: builtins.list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind.value)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        return [self._review_from_row(row) for row in rows]

    def list_audit_events(self, *, limit: int = 100) -> builtins.list[AuditEvent]:
        rows = self.conn.execute(
            "SELECT * FROM audit_events ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [self._audit_from_row(row) for row in rows]

    def list_application_events(
        self,
        application_key: str,
        *,
        limit: int = 100,
    ) -> builtins.list[ApplicationEvent]:
        rows = self.conn.execute(
            """
            SELECT * FROM application_events
            WHERE application_key = ?
            ORDER BY created_at DESC LIMIT ?
            """,
            (application_key, limit),
        ).fetchall()
        return [self._event_from_row(row) for row in rows]

    def get_retry_policy(self, application_key: str) -> RetryPolicy | None:
        row = self.conn.execute(
            "SELECT * FROM application_retry_policy WHERE application_key = ?",
            (application_key,),
        ).fetchone()
        return self._retry_from_row(row) if row else None

    # ----------------------------------------------------------------- writes
    def upsert(self, app: Application) -> None:
        if app.applied_at is None:
            row = self.conn.execute(
                "SELECT applied_at FROM applications WHERE key = ?", (app.key,)
            ).fetchone()
            if row and row["applied_at"]:
                try:
                    app.applied_at = datetime.fromisoformat(row["applied_at"])
                except ValueError:
                    pass
        app.updated_at = datetime.now(app.created_at.tzinfo)
        self.conn.execute(
            """
            INSERT INTO applications
                (key, platform, status, company, title, score,
                 created_at, updated_at, applied_at, data)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(key) DO UPDATE SET
                status=excluded.status,
                company=excluded.company,
                title=excluded.title,
                score=excluded.score,
                updated_at=excluded.updated_at,
                applied_at=COALESCE(excluded.applied_at, applications.applied_at),
                data=excluded.data
            """,
            (
                app.key,
                app.job.platform.value,
                app.status.value,
                app.job.company,
                app.job.title,
                app.match.score if app.match else None,
                app.created_at.isoformat(),
                app.updated_at.isoformat(),
                app.applied_at.isoformat() if app.applied_at else None,
                app.model_dump_json(),
            ),
        )
        self.conn.commit()

    def transition(
        self,
        application_key: str,
        to_status: ApplicationStatus,
        *,
        message: str = "",
    ) -> Application:
        app = self.get(application_key)
        if app is None:
            raise KeyError(f"application not found: {application_key}")
        from_status = app.status
        validate_transition(from_status, to_status)
        app.status = to_status
        self.upsert(app)
        self.append_application_event(
            application_key=application_key,
            from_status=from_status,
            to_status=to_status,
            message=message,
        )
        return app

    def claim_application(
        self,
        application_key: str,
        *,
        owner: str,
        ttl_seconds: int = 900,
    ) -> Application | None:
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=ttl_seconds)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM applications WHERE key = ?", (application_key,)
            ).fetchone()
            if row is None:
                self.conn.rollback()
                return None
            current_claim = row["claim_owner"]
            current_expiry = row["claim_expires_at"]
            if current_claim and current_expiry:
                try:
                    if datetime.fromisoformat(current_expiry) > now:
                        self.conn.rollback()
                        return None
                except ValueError:
                    self.conn.rollback()
                    return None
            app = Application.model_validate_json(row["data"])
            if app.status not in CLAIMABLE_STATUSES:
                self.conn.rollback()
                return None
            from_status = app.status
            validate_transition(from_status, ApplicationStatus.APPLYING)
            app.status = ApplicationStatus.APPLYING
            app.updated_at = now
            self.conn.execute(
                """
                UPDATE applications
                SET status = ?, updated_at = ?, data = ?,
                    claim_owner = ?, claimed_at = ?, claim_expires_at = ?
                WHERE key = ?
                """,
                (
                    app.status.value,
                    app.updated_at.isoformat(),
                    app.model_dump_json(),
                    owner,
                    now.isoformat(),
                    expires_at.isoformat(),
                    application_key,
                ),
            )
            self._insert_application_event(
                ApplicationEvent(
                    id=str(uuid.uuid4()),
                    application_key=application_key,
                    from_status=from_status,
                    to_status=ApplicationStatus.APPLYING,
                    message=f"claimed by {owner}",
                    created_at=now,
                )
            )
            self.conn.commit()
            return app
        except Exception:
            self.conn.rollback()
            raise

    def release_claim(
        self,
        application_key: str,
        *,
        owner: str,
        to_status: ApplicationStatus,
        message: str = "",
        app: Application | None = None,
    ) -> Application:
        now = datetime.now(timezone.utc)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM applications WHERE key = ?", (application_key,)
            ).fetchone()
            if row is None:
                raise KeyError(f"application not found: {application_key}")
            if row["claim_owner"] != owner:
                raise RuntimeError(f"application claim is not owned by {owner}: {application_key}")
            stored = Application.model_validate_json(row["data"])
            from_status = stored.status
            validate_transition(from_status, to_status)
            final_app = app or stored
            final_app.status = to_status
            final_app.updated_at = now
            if to_status == ApplicationStatus.APPLIED and final_app.applied_at is None:
                final_app.applied_at = now
            self.conn.execute(
                """
                UPDATE applications
                SET status = ?, updated_at = ?, applied_at = ?, data = ?,
                    claim_owner = NULL, claimed_at = NULL, claim_expires_at = NULL
                WHERE key = ?
                """,
                (
                    final_app.status.value,
                    final_app.updated_at.isoformat(),
                    final_app.applied_at.isoformat() if final_app.applied_at else None,
                    final_app.model_dump_json(),
                    application_key,
                ),
            )
            self._insert_application_event(
                ApplicationEvent(
                    id=str(uuid.uuid4()),
                    application_key=application_key,
                    from_status=from_status,
                    to_status=to_status,
                    message=message or f"released by {owner}",
                    created_at=now,
                )
            )
            self.conn.commit()
            return final_app
        except Exception:
            self.conn.rollback()
            raise

    def enqueue_review_action(
        self,
        *,
        kind: ActionKind,
        application_key: str,
        payload: dict[str, object],
        reason: str | None = None,
    ) -> ReviewAction:
        payload_hash = review_payload_hash(payload)
        existing = self.conn.execute(
            """
            SELECT * FROM review_actions
            WHERE kind = ? AND application_key = ? AND payload_hash = ?
              AND status IN (?, ?)
            ORDER BY created_at DESC LIMIT 1
            """,
            (
                kind.value,
                application_key,
                payload_hash,
                ReviewStatus.PENDING.value,
                ReviewStatus.APPROVED.value,
            ),
        ).fetchone()
        if existing:
            return self._review_from_row(existing)

        now = datetime.now(timezone.utc)
        action = ReviewAction(
            id=str(uuid.uuid4()),
            kind=kind,
            status=ReviewStatus.PENDING,
            application_key=application_key,
            payload_hash=payload_hash,
            payload=payload,
            reason=reason,
            created_at=now,
            updated_at=now,
        )
        self._insert_review(action)
        self.append_audit(
            "review.enqueued",
            application_key=application_key,
            message=f"Queued {kind.value} review action",
            payload={"review_id": action.id, "payload_hash": payload_hash, "payload": payload},
        )
        return action

    def approve_review_action(self, action_id: str) -> ReviewAction:
        action = self.get_review_action(action_id)
        if action is None:
            raise KeyError(f"review action not found: {action_id}")
        now = datetime.now(timezone.utc)
        self.conn.execute(
            """
            UPDATE review_actions
            SET status = ?, updated_at = ?, approved_at = ?
            WHERE id = ? AND status = ?
            """,
            (
                ReviewStatus.APPROVED.value,
                now.isoformat(),
                now.isoformat(),
                action_id,
                ReviewStatus.PENDING.value,
            ),
        )
        self.conn.commit()
        self.append_audit(
            "review.approved",
            application_key=action.application_key,
            message=f"Approved {action.kind.value} review action",
            payload={"review_id": action.id, "payload_hash": action.payload_hash},
        )
        updated = self.get_review_action(action_id)
        if updated is None:
            raise KeyError(f"review action not found after approve: {action_id}")
        return updated

    def reject_review_action(self, action_id: str, *, reason: str | None = None) -> ReviewAction:
        action = self.get_review_action(action_id)
        if action is None:
            raise KeyError(f"review action not found: {action_id}")
        now = datetime.now(timezone.utc)
        final_reason = reason or action.reason
        self.conn.execute(
            """
            UPDATE review_actions
            SET status = ?, updated_at = ?, reason = ?
            WHERE id = ? AND status IN (?, ?)
            """,
            (
                ReviewStatus.REJECTED.value,
                now.isoformat(),
                final_reason,
                action_id,
                ReviewStatus.PENDING.value,
                ReviewStatus.APPROVED.value,
            ),
        )
        self.conn.commit()
        self.append_audit(
            "review.rejected",
            application_key=action.application_key,
            message=f"Rejected {action.kind.value} review action",
            payload={"review_id": action.id, "reason": final_reason},
        )
        updated = self.get_review_action(action_id)
        if updated is None:
            raise KeyError(f"review action not found after reject: {action_id}")
        return updated

    def consume_review_action(
        self,
        *,
        kind: ActionKind,
        application_key: str,
        payload_hash: str,
    ) -> ReviewAction | None:
        row = self.conn.execute(
            """
            SELECT * FROM review_actions
            WHERE kind = ? AND application_key = ? AND payload_hash = ? AND status = ?
            ORDER BY approved_at ASC, created_at ASC
            LIMIT 1
            """,
            (kind.value, application_key, payload_hash, ReviewStatus.APPROVED.value),
        ).fetchone()
        if row is None:
            return None
        action = self._review_from_row(row)
        now = datetime.now(timezone.utc)
        self.conn.execute(
            """
            UPDATE review_actions
            SET status = ?, updated_at = ?, consumed_at = ?
            WHERE id = ? AND status = ?
            """,
            (
                ReviewStatus.CONSUMED.value,
                now.isoformat(),
                now.isoformat(),
                action.id,
                ReviewStatus.APPROVED.value,
            ),
        )
        self.conn.commit()
        self.append_audit(
            "review.consumed",
            application_key=application_key,
            message=f"Consumed {kind.value} review action",
            payload={"review_id": action.id, "payload_hash": payload_hash},
        )
        consumed = self.get_review_action(action.id)
        return consumed or action

    def append_audit(
        self,
        kind: str,
        *,
        application_key: str | None = None,
        message: str = "",
        payload: dict[str, object] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            id=str(uuid.uuid4()),
            kind=kind,
            application_key=application_key,
            message=message,
            payload=redact_payload(payload or {}),
            created_at=datetime.now(timezone.utc),
        )
        self.conn.execute(
            """
            INSERT INTO audit_events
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
        self.conn.commit()
        return event

    def append_application_event(
        self,
        *,
        application_key: str,
        from_status: ApplicationStatus | None,
        to_status: ApplicationStatus,
        message: str = "",
    ) -> ApplicationEvent:
        event = ApplicationEvent(
            id=str(uuid.uuid4()),
            application_key=application_key,
            from_status=from_status,
            to_status=to_status,
            message=message,
            created_at=datetime.now(timezone.utc),
        )
        self._insert_application_event(event)
        self.conn.commit()
        return event

    def set_retry_policy(self, policy: RetryPolicy) -> None:
        policy.updated_at = datetime.now(timezone.utc)
        self.conn.execute(
            """
            INSERT INTO application_retry_policy
                (application_key, disposition, attempts, next_retry_at, reason, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(application_key) DO UPDATE SET
                disposition = excluded.disposition,
                attempts = excluded.attempts,
                next_retry_at = excluded.next_retry_at,
                reason = excluded.reason,
                updated_at = excluded.updated_at
            """,
            (
                policy.application_key,
                policy.disposition.value,
                policy.attempts,
                policy.next_retry_at.isoformat() if policy.next_retry_at else None,
                policy.reason,
                policy.updated_at.isoformat(),
            ),
        )
        self.conn.commit()

    def record_prompt(
        self,
        *,
        application_key: str,
        task: str,
        prompt_hash: str,
        model: str | None = None,
        output_hash: str | None = None,
    ) -> PromptRecord:
        record = PromptRecord(
            id=str(uuid.uuid4()),
            application_key=application_key,
            task=task,
            model=model,
            prompt_hash=prompt_hash,
            output_hash=output_hash,
            created_at=datetime.now(timezone.utc),
        )
        self.conn.execute(
            """
            INSERT INTO prompt_records
                (id, application_key, task, model, prompt_hash, output_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.id,
                record.application_key,
                record.task,
                record.model,
                record.prompt_hash,
                record.output_hash,
                record.created_at.isoformat(),
            ),
        )
        self.conn.commit()
        return record

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self) -> Tracker:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --------------------------------------------------------------- helpers
    def _insert_review(self, action: ReviewAction) -> None:
        self.conn.execute(
            """
            INSERT INTO review_actions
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
        self.conn.commit()

    def _insert_application_event(self, event: ApplicationEvent) -> None:
        self.conn.execute(
            """
            INSERT INTO application_events
                (id, application_key, from_status, to_status, message, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                event.id,
                event.application_key,
                event.from_status.value if event.from_status else None,
                event.to_status.value,
                event.message,
                event.created_at.isoformat(),
            ),
        )

    @staticmethod
    def _review_from_row(row: sqlite3.Row) -> ReviewAction:
        action = ReviewAction.model_validate_json(row["payload"])
        return action.model_copy(
            update={
                "status": ReviewStatus(row["status"]),
                "reason": row["reason"],
                "updated_at": datetime.fromisoformat(row["updated_at"]),
                "approved_at": (
                    datetime.fromisoformat(row["approved_at"]) if row["approved_at"] else None
                ),
                "consumed_at": (
                    datetime.fromisoformat(row["consumed_at"]) if row["consumed_at"] else None
                ),
            }
        )

    @staticmethod
    def _audit_from_row(row: sqlite3.Row) -> AuditEvent:
        return AuditEvent.model_validate_json(row["payload"])

    @staticmethod
    def _event_from_row(row: sqlite3.Row) -> ApplicationEvent:
        return ApplicationEvent(
            id=row["id"],
            application_key=row["application_key"],
            from_status=ApplicationStatus(row["from_status"]) if row["from_status"] else None,
            to_status=ApplicationStatus(row["to_status"]),
            message=row["message"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    @staticmethod
    def _retry_from_row(row: sqlite3.Row) -> RetryPolicy:
        return RetryPolicy(
            application_key=row["application_key"],
            disposition=RetryDisposition(row["disposition"]),
            attempts=int(row["attempts"]),
            next_retry_at=(
                datetime.fromisoformat(row["next_retry_at"]) if row["next_retry_at"] else None
            ),
            reason=row["reason"],
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
