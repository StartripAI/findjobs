"""Application state transition tests."""

from __future__ import annotations

import pytest

from findjobs.models import ApplicationStatus
from findjobs.state import InvalidTransition, validate_transition


def test_valid_apply_transition_path():
    validate_transition(ApplicationStatus.PREVIEWED, ApplicationStatus.APPLYING)
    validate_transition(ApplicationStatus.APPLYING, ApplicationStatus.APPLIED)
    validate_transition(ApplicationStatus.APPLIED, ApplicationStatus.REPLIED)


def test_invalid_terminal_transition_raises():
    with pytest.raises(InvalidTransition):
        validate_transition(ApplicationStatus.CLOSED, ApplicationStatus.APPLIED)
