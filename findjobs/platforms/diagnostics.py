"""Shared selector diagnostics for platform adapters."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .base import AdapterContract, PlatformHealth


def sanitize_artifact_name(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-")[:120] or "artifact"


async def count_selector_hits(page: Any, selector: str) -> int:
    try:
        return int(await page.locator(selector).count())
    except Exception:  # noqa: BLE001
        return 0


async def evaluate_contract(page: Any, contract: AdapterContract) -> PlatformHealth:
    selector_hits: dict[str, int] = {}
    issues: list[str] = []
    for group_name, probes in (
        ("search", contract.search),
        ("detail", contract.detail),
        ("apply", contract.apply),
        ("chat", contract.chat),
    ):
        for probe in probes:
            hits = 0
            for selector in probe.selectors:
                hits += await count_selector_hits(page, selector)
            key = f"{group_name}.{probe.name}"
            selector_hits[key] = hits
            if probe.required and hits == 0:
                issues.append(f"missing required selector: {key}")
    text = ""
    try:
        text = await page.locator("body").inner_text()
    except Exception:  # noqa: BLE001
        pass
    markers = [
        marker
        for marker in [*contract.login_markers, *contract.limit_markers]
        if marker and marker in text
    ]
    return PlatformHealth(
        platform=contract.platform,
        ok=not issues,
        selector_hits=selector_hits,
        markers=markers,
        issues=issues,
    )


def artifact_path(base_dir: str | Path, platform: str, action: str, job_key: str, suffix: str) -> Path:
    safe = sanitize_artifact_name(f"{action}-{job_key}")
    directory = Path(base_dir).expanduser() / "diagnostics" / platform
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{safe}.{suffix}"
