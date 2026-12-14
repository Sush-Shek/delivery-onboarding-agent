"""Planner behaviour: offline plan, Claude plan via a fake client, cache and fallback."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import anthropic
import httpx

from onboarding_agent.agent.planner import ClaudePlanner, OfflinePlanner, build_planner
from onboarding_agent.cache import MemoryCache
from onboarding_agent.config import Settings
from onboarding_agent.models import Language, PlanItem, ProjectSpec

SPEC = ProjectSpec(
    name="ledger-api", language=Language.PYTHON, description="ledger api for payments"
)


def _catalogue(spec: ProjectSpec) -> tuple[PlanItem, ...]:
    return (
        PlanItem(path="pyproject.toml", category="config", purpose="Project metadata."),
        PlanItem(path="Dockerfile", category="container", purpose="Container image."),
    )


OFFLINE = OfflinePlanner(_catalogue)


def _settings() -> Settings:
    return Settings(_env_file=None, anthropic_api_key="sk-test", agent_offline=False)  # type: ignore[call-arg]


class _FakeMessages:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self._result, self._error, self.calls = result, error, 0

    def parse(self, **_: Any) -> Any:
        self.calls += 1
        if self._error:
            raise self._error
        return self._result


def _client(messages: _FakeMessages) -> Any:
    return SimpleNamespace(messages=messages)


def test_offline_plan_has_catalogue_and_risks() -> None:
    plan = OFFLINE.propose(SPEC, feedback="use postgres")
    assert plan.source == "offline" and any("postgres" in r for r in plan.risks)
    assert any(i.path == "Dockerfile" for i in plan.items)


def test_build_planner_offline_without_key() -> None:
    assert isinstance(
        build_planner(Settings(_env_file=None), MemoryCache(10, 60), _catalogue), OfflinePlanner
    )  # type: ignore[call-arg]


def test_claude_plan_is_used_and_cached() -> None:
    base = OFFLINE.propose(SPEC)
    parsed = SimpleNamespace(
        summary="Claude summary here",
        item_purposes={base.items[0].path: "custom purpose"},
        risks=["r1"],
    )
    result = SimpleNamespace(
        stop_reason="end_turn",
        parsed_output=parsed,
        usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0),
    )
    fake = _FakeMessages(result)
    planner = ClaudePlanner(_settings(), MemoryCache(10, 60), _catalogue, client=_client(fake))
    plan = planner.propose(SPEC)
    assert plan.source == "claude" and plan.summary == "Claude summary here"
    assert plan.items[0].purpose == "custom purpose" and plan.risks == ("r1",)
    again = planner.propose(SPEC)
    assert again.source == "cache" and fake.calls == 1


def test_system_prefix_is_cached_and_user_turn_is_specific() -> None:
    planner = ClaudePlanner(
        _settings(), MemoryCache(10, 60), _catalogue, client=_client(_FakeMessages(None))
    )
    blocks = planner._system_blocks(OFFLINE.propose(SPEC))
    assert blocks[-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert "Standards:" in blocks[-1]["text"]
    assert "cache_control" not in blocks[0]


def test_api_failure_falls_back_to_offline() -> None:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.APIStatusError("boom", response=httpx.Response(500, request=request), body=None)
    planner = ClaudePlanner(
        _settings(), MemoryCache(10, 60), _catalogue, client=_client(_FakeMessages(error=err))
    )
    assert planner.propose(SPEC).source == "offline"


def test_refusal_falls_back_to_offline() -> None:
    result = SimpleNamespace(stop_reason="refusal", parsed_output=None, usage=None)
    planner = ClaudePlanner(
        _settings(), MemoryCache(10, 60), _catalogue, client=_client(_FakeMessages(result))
    )
    assert planner.propose(SPEC).source == "offline"
