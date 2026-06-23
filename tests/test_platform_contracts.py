"""Adapter contract and diagnostics tests."""

from __future__ import annotations

from findjobs.models import Platform, Resume
from findjobs.platforms import REGISTRY


def test_every_adapter_declares_contract_selectors():
    for platform, cls in REGISTRY.items():
        adapter = cls(Resume(name="t"), dry_run=True)
        contract = adapter.contract()
        assert contract.platform == platform
        assert contract.search or platform == Platform.GENERIC
        assert contract.apply
        if cls.supports_chat:
            assert contract.chat
