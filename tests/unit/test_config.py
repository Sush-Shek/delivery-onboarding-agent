"""Settings validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from onboarding_agent.config import Settings


def test_defaults_are_offline_without_key(settings: Settings) -> None:
    assert settings.live_planning_enabled is False
    assert settings.safe_dict()["anthropic_api_key"] == "unset"


def test_rejects_non_claude_model() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, agent_model="gpt-x")  # type: ignore[call-arg]


def test_rejects_bad_port() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, port=70000)  # type: ignore[call-arg]


def test_secret_presence_is_flagged_not_logged() -> None:
    s = Settings(_env_file=None, anthropic_api_key="sk-test", agent_offline=False)  # type: ignore[call-arg]
    assert s.live_planning_enabled is True
    assert "sk-test" not in str(s.safe_dict())
