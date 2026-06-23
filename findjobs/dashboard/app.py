"""Local FastAPI dashboard for tracker review and CRM state."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import load_config
from ..models import ApplicationStatus, ReviewStatus
from ..preferences import Preferences, load_preferences, save_preferences
from ..tracker import Tracker


def create_app(config_path: str | Path = "config.yaml"):
    try:
        from fastapi import FastAPI, HTTPException
        from fastapi.staticfiles import StaticFiles
    except ImportError as exc:  # pragma: no cover - optional extra
        raise RuntimeError("Dashboard requires: pip install 'findjobs[dashboard]'") from exc

    config = load_config(config_path)
    data_dir = config.resolved_data_dir
    db_path = data_dir / "findjobs.db"
    app = FastAPI(title="findjobs dashboard")

    def tracker() -> Tracker:
        return Tracker(db_path)

    @app.get("/api/summary")
    def summary() -> dict[str, Any]:
        with tracker() as t:
            return {
                "stats": t.stats(),
                "applied_today": t.count_applied_today(),
                "pending_reviews": len(t.list_review_actions(status=ReviewStatus.PENDING, limit=100000)),
            }

    @app.get("/api/applications")
    def applications(
        status: str | None = None,
        platform: str | None = None,
        q: str | None = None,
        min_score: float | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        with tracker() as t:
            status_filter = ApplicationStatus(status) if status else None
            apps = t.list(status=status_filter, limit=limit)
        out: list[dict[str, Any]] = []
        for item in apps:
            if platform and item.job.platform.value != platform:
                continue
            if q:
                text = f"{item.job.title} {item.job.company}".lower()
                if q.lower() not in text:
                    continue
            score = item.match.score if item.match else None
            if min_score is not None and (score is None or score < min_score):
                continue
            out.append(_app_dict(item))
        return out

    @app.get("/api/applications/{application_key}")
    def application_detail(application_key: str) -> dict[str, Any]:
        with tracker() as t:
            item = t.get(application_key)
        if item is None:
            raise HTTPException(status_code=404, detail="application not found")
        return _app_dict(item, detail=True)

    @app.post("/api/applications/{application_key}/approve")
    def approve(application_key: str) -> dict[str, Any]:
        with tracker() as t:
            pending = [
                action
                for action in t.list_review_actions(status=ReviewStatus.PENDING, limit=100000)
                if action.application_key == application_key
            ]
            if not pending:
                raise HTTPException(status_code=404, detail="pending review not found")
            action = t.approve_review_action(pending[0].id)
            return {"review_id": action.id, "status": action.status.value}

    @app.post("/api/applications/{application_key}/reject")
    def reject(application_key: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        reason = str((body or {}).get("reason") or "rejected from dashboard")
        with tracker() as t:
            item = t.get(application_key)
            if item is None:
                raise HTTPException(status_code=404, detail="application not found")
            item.status = ApplicationStatus.SKIPPED
            item.skip_reason = reason
            t.upsert(item)
            for action in t.list_review_actions(status=ReviewStatus.PENDING, limit=100000):
                if action.application_key == application_key:
                    t.reject_review_action(action.id, reason=reason)
        return {"status": "skipped", "reason": reason}

    @app.post("/api/applications/{application_key}/rollback")
    def rollback(application_key: str) -> dict[str, Any]:
        with tracker() as t:
            item = t.get(application_key)
            if item is None:
                raise HTTPException(status_code=404, detail="application not found")
            if item.status not in {ApplicationStatus.PREVIEWED, ApplicationStatus.QUEUED}:
                raise HTTPException(status_code=400, detail="only previewed/queued can roll back locally")
            item.status = ApplicationStatus.DISCOVERED
            item.skip_reason = "rolled back locally"
            t.upsert(item)
        return {"status": "discovered"}

    @app.patch("/api/applications/{application_key}/crm")
    def patch_crm(application_key: str, body: dict[str, Any]) -> dict[str, Any]:
        allowed = {"notes", "next_action", "interview_at"}
        with tracker() as t:
            item = t.get(application_key)
            if item is None:
                raise HTTPException(status_code=404, detail="application not found")
            item.crm.update({key: value for key, value in body.items() if key in allowed})
            t.upsert(item)
            return item.crm

    @app.get("/api/preferences")
    def get_preferences() -> dict[str, Any]:
        return load_preferences(data_dir).model_dump()

    @app.patch("/api/preferences")
    def patch_preferences(body: dict[str, Any]) -> dict[str, Any]:
        current = load_preferences(data_dir).model_dump()
        current.update(body)
        saved = save_preferences(data_dir, Preferences.model_validate(current))
        return saved.model_dump()

    static_dir = Path(__file__).parent / "static"
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
    return app


def _app_dict(item, *, detail: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "key": item.key,
        "platform": item.job.platform.value,
        "status": item.status.value,
        "title": item.job.title,
        "company": item.job.company,
        "score": item.match.score if item.match else None,
        "greeting": item.greeting,
        "skip_reason": item.skip_reason,
        "crm": item.crm,
        "diagnostics": item.diagnostics,
        "updated_at": item.updated_at.isoformat(),
    }
    if detail:
        data["job"] = item.job.model_dump(mode="json")
        data["messages"] = [msg.model_dump(mode="json") for msg in item.messages]
        data["match"] = item.match.model_dump(mode="json") if item.match else None
    return data
