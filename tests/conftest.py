"""Shared fixtures: hermetic settings, offline planner, temporary workspace."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault(
    "APP_ENV", "test"
)  # keep the module-level app quiet (no console span exporter)
os.environ.setdefault("AGENT_OFFLINE", "true")

import pytest
from fastapi.testclient import TestClient

from onboarding_agent.agent.planner import OfflinePlanner
from onboarding_agent.audit import AuditLedger
from onboarding_agent.config import Settings
from onboarding_agent.generators import ProjectGenerator
from onboarding_agent.harness import Harness, SessionStore
from onboarding_agent.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings that never read .env and never call the API."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="test",
        agent_offline=True,
        audit_log_path=tmp_path / "audit.jsonl",
        workspace_root=tmp_path / "generated",
    )


@pytest.fixture
def ledger(tmp_path: Path) -> AuditLedger:
    return AuditLedger(tmp_path / "audit.jsonl", mirror_to_log=False)


@pytest.fixture
def harness(tmp_path: Path, ledger: AuditLedger) -> Harness:
    return Harness(
        store=SessionStore(ttl_seconds=600),
        planner=OfflinePlanner(),
        generator=ProjectGenerator(tmp_path / "generated"),
        ledger=ledger,
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))
