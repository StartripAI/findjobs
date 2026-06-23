"""Application lifecycle transition rules."""

from __future__ import annotations

from .models import ApplicationStatus


class InvalidTransition(ValueError):
    """Raised when a tracker status transition is not allowed."""


TERMINAL_STATUSES = {
    ApplicationStatus.APPLIED,
    ApplicationStatus.SKIPPED,
    ApplicationStatus.REJECTED,
    ApplicationStatus.CLOSED,
}

CLAIMABLE_STATUSES = {
    ApplicationStatus.PREVIEWED,
    ApplicationStatus.SCORED,
    ApplicationStatus.QUEUED,
    ApplicationStatus.FAILED,
}

ALLOWED_TRANSITIONS: dict[ApplicationStatus, set[ApplicationStatus]] = {
    ApplicationStatus.DISCOVERED: {
        ApplicationStatus.SCORED,
        ApplicationStatus.SKIPPED,
        ApplicationStatus.PREVIEWED,
        ApplicationStatus.QUEUED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.SCORED: {
        ApplicationStatus.PREVIEWED,
        ApplicationStatus.QUEUED,
        ApplicationStatus.SKIPPED,
        ApplicationStatus.APPLYING,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.PREVIEWED: {
        ApplicationStatus.QUEUED,
        ApplicationStatus.APPLYING,
        ApplicationStatus.SKIPPED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.QUEUED: {
        ApplicationStatus.APPLYING,
        ApplicationStatus.SKIPPED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.APPLYING: {
        ApplicationStatus.APPLIED,
        ApplicationStatus.QUEUED,
        ApplicationStatus.FAILED,
        ApplicationStatus.SKIPPED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.APPLIED: {
        ApplicationStatus.REPLIED,
        ApplicationStatus.CHATTING,
        ApplicationStatus.ESCALATED,
        ApplicationStatus.INTERVIEW,
        ApplicationStatus.REJECTED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.REPLIED: {
        ApplicationStatus.CHATTING,
        ApplicationStatus.ESCALATED,
        ApplicationStatus.INTERVIEW,
        ApplicationStatus.REJECTED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.CHATTING: {
        ApplicationStatus.REPLIED,
        ApplicationStatus.ESCALATED,
        ApplicationStatus.INTERVIEW,
        ApplicationStatus.REJECTED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.ESCALATED: {
        ApplicationStatus.CHATTING,
        ApplicationStatus.INTERVIEW,
        ApplicationStatus.REJECTED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.FAILED: {
        ApplicationStatus.QUEUED,
        ApplicationStatus.APPLYING,
        ApplicationStatus.SKIPPED,
        ApplicationStatus.CLOSED,
    },
    ApplicationStatus.SKIPPED: {ApplicationStatus.QUEUED, ApplicationStatus.CLOSED},
    ApplicationStatus.INTERVIEW: {ApplicationStatus.REJECTED, ApplicationStatus.CLOSED},
    ApplicationStatus.REJECTED: {ApplicationStatus.CLOSED},
    ApplicationStatus.CLOSED: set(),
}


def validate_transition(
    from_status: ApplicationStatus | None,
    to_status: ApplicationStatus,
) -> None:
    if from_status is None or from_status == to_status:
        return
    if to_status not in ALLOWED_TRANSITIONS.get(from_status, set()):
        raise InvalidTransition(f"invalid application transition: {from_status.value} -> {to_status.value}")
