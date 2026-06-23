"""Safety policy helpers for external side effects.

The rest of the codebase should not infer safety from the legacy `dry_run`
boolean directly. `resolve_mode` is the compatibility boundary: old configs keep
working, while new code reasons in explicit modes.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .config import Config
from .models import ActionKind, RunMode


class ConsentError(RuntimeError):
    """Raised when an external side effect lacks explicit user consent."""


def resolve_mode(config: Config) -> RunMode:
    if config.run.mode is not None:
        return config.run.mode
    return RunMode.PREVIEW if config.run.dry_run else RunMode.SUPERVISED_LIVE


def is_side_effect_free(config: Config) -> bool:
    return resolve_mode(config) in {RunMode.PREVIEW, RunMode.ASSIST}


def require_consent(config: Config, action: ActionKind) -> None:
    mode = resolve_mode(config)
    if action == ActionKind.APPLY:
        if mode in {RunMode.PREVIEW, RunMode.ASSIST}:
            raise ConsentError(f"{mode.value} mode cannot submit applications")
        if mode == RunMode.LIVE and not config.consent.live_actions:
            raise ConsentError("live application requires consent.live_actions=true")
        return
    if action == ActionKind.CHAT_REPLY:
        if mode in {RunMode.PREVIEW, RunMode.ASSIST, RunMode.SUPERVISED_LIVE}:
            raise ConsentError(f"{mode.value} mode cannot send chat replies directly")
        if not config.consent.auto_chat:
            raise ConsentError("auto chat send requires consent.auto_chat=true")
        if not config.consent.live_actions:
            raise ConsentError("live chat send requires consent.live_actions=true")
        return
    if action == ActionKind.NOTIFY:
        if not config.consent.webhook_notifications:
            raise ConsentError("webhook notifications require consent.webhook_notifications=true")
        return
    if action == ActionKind.RESUME_UPLOAD and not config.consent.resume_upload:
        raise ConsentError("resume upload requires consent.resume_upload=true")


def review_payload_hash(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


_SECRET_KEYS = {
    "api_key",
    "token",
    "secret",
    "password",
    "notify_webhook",
    "webhook",
}
_CONTACT_KEYS = {"phone", "email", "resume_file", "image_resume_path"}


def redact_payload(payload: Any) -> Any:
    if isinstance(payload, dict):
        out: dict[str, Any] = {}
        for key, value in payload.items():
            lowered = str(key).lower()
            if lowered in _SECRET_KEYS or any(marker in lowered for marker in _SECRET_KEYS):
                out[key] = "[redacted-secret]"
            elif lowered in _CONTACT_KEYS:
                out[key] = "[redacted-contact]"
            else:
                out[key] = redact_payload(value)
        return out
    if isinstance(payload, list):
        return [redact_payload(item) for item in payload]
    return payload
