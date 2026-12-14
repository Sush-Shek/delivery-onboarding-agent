"""Automatic publishing after generation, with a fake publisher."""

from __future__ import annotations

from pathlib import Path

import pytest

from onboarding_agent.agent.planner import OfflinePlanner
from onboarding_agent.audit import AuditLedger
from onboarding_agent.generators import CookiecutterGenerator
from onboarding_agent.harness import Harness, SessionStore
from onboarding_agent.models import Decision, SessionState

PROMPT = "Onboard a Python service called payments-ledger for confidential data on Azure"


class _FakePublisher:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[str] = []
        self.fail = fail

    def publish(self, name: str, directory: str, description: str) -> str:
        self.calls.append(name)
        if self.fail:
            raise RuntimeError("github down")
        return f"https://github.com/example/{name}"


def _harness(
    tmp_path: Path, generator: CookiecutterGenerator, publisher: _FakePublisher, auto: bool = True
) -> Harness:
    return Harness(
        store=SessionStore(600),
        planner=OfflinePlanner(generator.catalogue),
        generator=generator,
        ledger=AuditLedger(tmp_path / "a.jsonl", mirror_to_log=False),
        publisher=publisher,  # type: ignore[arg-type]
        auto_publish=auto,
    )


def test_accept_publishes_and_returns_url(tmp_path: Path, generator: CookiecutterGenerator) -> None:
    pub = _FakePublisher()
    h = _harness(tmp_path, generator, pub)
    s = h.start(PROMPT)
    s = h.decide(s.id, Decision(verdict="accept"))
    assert s.state is SessionState.PUBLISHED
    assert s.artifact is not None
    assert s.artifact.repository_url == "https://github.com/example/payments-ledger"
    assert pub.calls == ["payments-ledger"]


def test_publish_failure_keeps_archive(tmp_path: Path, generator: CookiecutterGenerator) -> None:
    h = _harness(tmp_path, generator, _FakePublisher(fail=True))
    s = h.start(PROMPT)
    s = h.decide(s.id, Decision(verdict="accept"))
    assert s.state is SessionState.GENERATED
    assert s.error is not None
    assert "publish failed" in s.error


def test_manual_publish_when_auto_off(tmp_path: Path, generator: CookiecutterGenerator) -> None:
    pub = _FakePublisher()
    h = _harness(tmp_path, generator, pub, auto=False)
    s = h.start(PROMPT)
    s = h.decide(s.id, Decision(verdict="accept"))
    assert s.state is SessionState.GENERATED
    s = h.publish(s.id)
    assert s.state is SessionState.PUBLISHED
    with pytest.raises(Exception, match="expected generated"):
        h.publish(s.id)
