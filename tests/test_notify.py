"""Tests for outbound notification privacy defaults."""

from __future__ import annotations

import httpx

from findjobs.notify import notify


def test_notify_rejects_plain_http_webhook(monkeypatch):
    called = False

    def fake_post(*args, **kwargs):
        nonlocal called
        called = True
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "post", fake_post)

    assert notify("http://example.com/hook", "title", "body") is False
    assert called is False
