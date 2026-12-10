"""Shared test configuration."""

import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def local_dev_mode(monkeypatch):
    """Keep unit/API tests hermetic and unauthenticated unless they opt in."""
    monkeypatch.setattr(settings, "auth_enabled", False)
    monkeypatch.setattr(settings, "rate_limit_per_minute", 0)
