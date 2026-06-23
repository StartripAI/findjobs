"""Browser failure artifact capture tests."""

from __future__ import annotations

import pytest

from findjobs.browser.session import BrowserSession


class _FakePage:
    async def content(self):
        return "<html><body>failed</body></html>"

    async def screenshot(self, *, path: str, full_page: bool):
        with open(path, "wb") as fh:
            fh.write(b"png")


@pytest.mark.asyncio
async def test_capture_failure_writes_artifacts(tmp_path):
    session = BrowserSession(tmp_path)
    paths = await session.capture_failure(
        _FakePage(),
        platform="boss",
        action="apply",
        job_key="boss:a1",
    )

    assert len(paths) == 2
    assert all("diagnostics/boss" in path for path in paths)
