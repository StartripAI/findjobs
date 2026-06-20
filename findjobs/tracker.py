"""Local SQLite tracking of every job the tool engages with.

The tracker is the memory of findjobs: it dedupes (never greet the same posting
twice), enforces daily quotas (count today's submissions), and gives the user a
queryable history of what was applied to, skipped, or is mid-conversation. It is
local-first — a single ``findjobs.db`` file under the data directory — and stores
the full :class:`~findjobs.models.Application` as JSON alongside a few indexed
columns for fast filtering.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from .models import Application, ApplicationStatus, Platform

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
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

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

    def count_applied_today(self, platform: Platform | None = None) -> int:
        today = datetime.now().strftime("%Y-%m-%d")
        placeholders = ",".join("?" for _ in _APPLIED_STATUSES)
        sql = (
            f"SELECT COUNT(*) AS n FROM applications "
            f"WHERE status IN ({placeholders}) AND applied_at LIKE ?"
        )
        params: list[object] = [*_APPLIED_STATUSES, f"{today}%"]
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
    ) -> list[Application]:
        sql = "SELECT data FROM applications"
        clauses: list[str] = []
        params: list[object] = []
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

    def conversations_needing_reply(self) -> list[Application]:
        """Applications where the recruiter replied and it is our move."""
        return self.list(status=ApplicationStatus.REPLIED, limit=200) + self.list(
            status=ApplicationStatus.CHATTING, limit=200
        )

    # ----------------------------------------------------------------- writes
    def upsert(self, app: Application) -> None:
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

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self) -> Tracker:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
