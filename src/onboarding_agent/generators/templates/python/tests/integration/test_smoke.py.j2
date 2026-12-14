"""Smoke tests against a deployed environment. Run with TARGET_URL set and ``-m smoke``."""

from __future__ import annotations

import os

import httpx
import pytest

pytestmark = pytest.mark.smoke
TARGET = os.environ.get("TARGET_URL", "")


@pytest.mark.skipif(not TARGET, reason="TARGET_URL not set")
def test_health_endpoints() -> None:
    with httpx.Client(base_url=TARGET, timeout=10) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 200
