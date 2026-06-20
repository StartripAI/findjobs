"""Tests for the platform registry and adapter wiring.

These do not drive a browser — they verify every adapter is registered, conforms
to the interface, and that the generic ATS detection works."""

from __future__ import annotations

import inspect

import pytest

from findjobs.models import Platform, Resume
from findjobs.platforms import REGISTRY, get_platform
from findjobs.platforms.base import Platform as PlatformBase
from findjobs.platforms.generic_web import _detect_ats


def test_registry_covers_all_platforms():
    assert set(REGISTRY) == set(Platform)


@pytest.mark.parametrize("platform", list(Platform))
def test_adapter_instantiable_and_conformant(platform):
    cls = get_platform(platform)
    assert issubclass(cls, PlatformBase)
    adapter = cls(Resume(name="t"), dry_run=True)
    assert adapter.platform == platform
    # required interface methods exist and are coroutines / async generators
    assert inspect.iscoroutinefunction(adapter.ensure_login)
    assert inspect.iscoroutinefunction(adapter.apply)
    assert inspect.isasyncgenfunction(adapter.search)


def test_chat_capability_flags():
    # Boss直聘 and 猎聘 support chat; the form-submit platforms do not.
    assert get_platform(Platform.BOSS).supports_chat is True
    assert get_platform(Platform.LIEPIN).supports_chat is True
    assert get_platform(Platform.JOB51).supports_chat is False
    assert get_platform(Platform.ZHILIAN).supports_chat is False


@pytest.mark.parametrize(
    "url, ats",
    [
        ("https://boards.greenhouse.io/acme/jobs/123", "greenhouse"),
        ("https://jobs.lever.co/acme/abc", "lever"),
        ("https://jobs.ashbyhq.com/acme/xyz", "ashby"),
        ("https://acme.wd1.myworkdayjobs.com/careers/job/123", "workday"),
        ("https://careers.example.com/job/1", "generic"),
    ],
)
def test_detect_ats(url, ats):
    assert _detect_ats(url) == ats


def test_unknown_platform_raises():
    with pytest.raises(KeyError):
        get_platform("not-a-platform")  # type: ignore[arg-type]
