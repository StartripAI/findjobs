"""Human-like pacing helpers.

Automation that fires actions at machine speed is both rude to the platform and
the fastest way to get an account rate-limited. These helpers add randomised,
human-scale delays and typing so the tool behaves like an attentive person, not
a script. They are deliberately conservative — the goal is sustainable, polite
automation of *your own* account, not high-volume scraping.
"""

from __future__ import annotations

import asyncio
import secrets


def jitter(low: float, high: float) -> float:
    """A uniform-ish random float in [low, high] using a CSPRNG.

    (``Math.random``/``random`` style helpers are avoided so the value is fresh
    every call regardless of process-level seeding.)
    """
    if high <= low:
        return max(low, 0.0)
    span = high - low
    # 53 bits of randomness mapped into the span
    frac = secrets.randbits(53) / float(1 << 53)
    return low + frac * span


async def human_delay(low: float = 0.6, high: float = 1.8) -> None:
    """Sleep a human-scale random interval."""
    await asyncio.sleep(jitter(low, high))


async def human_type(
    locator,
    text: str,
    *,
    min_delay: float = 0.04,
    max_delay: float = 0.16,
    clear: bool = True,
) -> None:
    """Type ``text`` into a Playwright locator one character at a time with
    randomised inter-key delays, the way a person would."""
    await locator.click()
    if clear:
        try:
            await locator.fill("")
        except Exception:  # noqa: BLE001 - contenteditable fallbacks vary by site
            await locator.press("Meta+A")
            await locator.press("Backspace")
    for ch in text:
        await locator.type(ch, delay=jitter(min_delay, max_delay) * 1000)
    await asyncio.sleep(jitter(0.2, 0.6))


# Injected before any page script runs to soften the most obvious automation
# fingerprints. This is not a defeat-detection arms race — it only removes the
# trivially-detectable ``navigator.webdriver`` flag and a couple of Chromium
# headless tells, so a normal logged-in session is not flagged on sight.
STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
window.chrome = window.chrome || { runtime: {} };
Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'] });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
"""
