"""A shared, persistent Playwright browser session.

One :class:`BrowserSession` is created per run and handed to every platform
adapter. It owns a single persistent Chromium context (so logins survive across
runs) and hands out pages. It is an async context manager:

    async with BrowserSession(data_dir, headless=False) as session:
        page = await session.new_page()
        ...
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from .humanize import STEALTH_INIT_SCRIPT

logger = logging.getLogger("findjobs.browser")

# A current, realistic desktop Chrome UA string. Kept here so it is easy to bump.
_DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_LAUNCH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--no-default-browser-check",
    "--no-first-run",
    "--disable-infobars",
    "--start-maximized",
]


class BrowserSession:
    """Owns the Playwright lifecycle and a persistent browser context."""

    def __init__(
        self,
        data_dir: str | Path,
        *,
        headless: bool = False,
        locale: str = "zh-CN",
        timezone: str = "Asia/Shanghai",
        user_agent: str | None = None,
    ):
        self.profile_dir = Path(data_dir).expanduser() / "browser_profile"
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.headless = headless
        self.locale = locale
        self.timezone = timezone
        self.user_agent = user_agent or _DEFAULT_UA

        self._pw: Any = None
        self.context: Any = None

    async def __aenter__(self) -> BrowserSession:
        await self.start()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    async def start(self) -> None:
        try:
            from playwright.async_api import async_playwright  # type: ignore
        except ImportError as exc:  # pragma: no cover - core dep
            raise RuntimeError(
                "缺少 playwright 依赖。请执行: pip install playwright && playwright install chromium"
            ) from exc

        self._pw = await async_playwright().start()
        logger.info("启动浏览器 (headless=%s, profile=%s)", self.headless, self.profile_dir)
        self.context = await self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            headless=self.headless,
            args=_LAUNCH_ARGS,
            locale=self.locale,
            timezone_id=self.timezone,
            user_agent=self.user_agent,
            viewport={"width": 1440, "height": 900},
            ignore_default_args=["--enable-automation"],
        )
        await self.context.add_init_script(STEALTH_INIT_SCRIPT)
        self.context.set_default_timeout(30_000)

    async def new_page(self) -> Any:
        if self.context is None:
            raise RuntimeError("BrowserSession 未启动")
        # Reuse the initial blank page Playwright opens, otherwise create one.
        if self.context.pages:
            page = self.context.pages[0]
            if page.url in ("about:blank", ""):
                return page
        return await self.context.new_page()

    async def close(self) -> None:
        try:
            if self.context is not None:
                await self.context.close()
        finally:
            if self._pw is not None:
                await self._pw.stop()
            self.context = None
            self._pw = None
            logger.info("浏览器已关闭")
