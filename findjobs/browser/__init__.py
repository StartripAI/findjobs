"""Browser layer: a single persistent, human-like Playwright session that all
platform adapters share.

Why a *persistent* context: Chinese recruitment sites authenticate by QR-code
scan and keep you signed in via cookies. A persistent user-data directory means
the user logs into each site once (by scanning a QR with their phone) and stays
logged in across runs — exactly how a real browser behaves. Nothing about the
login leaves the machine.
"""

from __future__ import annotations

from .humanize import human_delay, human_type, jitter
from .session import BrowserSession

__all__ = ["BrowserSession", "human_delay", "human_type", "jitter"]
