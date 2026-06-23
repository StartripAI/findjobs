"""Safety checks for the generic ATS adapter."""

from __future__ import annotations

import pytest

from findjobs.models import Job, Platform, Resume
from findjobs.platforms.generic_web import GenericWebPlatform


class _FakePage:
    url = "https://boards.greenhouse.io/acme/jobs/1"

    def locator(self, selector):
        raise AssertionError("resume upload must not touch file inputs without consent")


@pytest.mark.asyncio
async def test_generic_dry_run_does_not_open_or_fill_form(monkeypatch):
    adapter = GenericWebPlatform(
        Resume(name="Jane Doe", email="jane@example.com", phone="13800000000"),
        dry_run=True,
    )
    job = Job(platform=Platform.GENERIC, external_id=_FakePage.url, url=_FakePage.url)

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("dry-run must not mutate the page")

    monkeypatch.setattr(adapter, "_open_form", fail_if_called)
    monkeypatch.setattr(adapter, "_upload_resume", fail_if_called)
    monkeypatch.setattr(adapter, "_answer_free_text", fail_if_called)

    result = await adapter.apply(_FakePage(), job, "")

    assert result.outcome.value == "submitted"
    assert "未提交" in result.message


@pytest.mark.asyncio
async def test_generic_resume_upload_requires_consent(tmp_path):
    resume_file = tmp_path / "resume.pdf"
    resume_file.write_bytes(b"%PDF")
    adapter = GenericWebPlatform(
        Resume(name="Jane Doe", resume_file=str(resume_file)),
        dry_run=False,
        allow_resume_upload=False,
    )

    assert await adapter._upload_resume(_FakePage()) is False
