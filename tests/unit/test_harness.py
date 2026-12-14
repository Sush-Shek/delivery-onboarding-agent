"""State machine, human gate and audit."""

from __future__ import annotations

import pytest

from onboarding_agent.audit import AuditLedger
from onboarding_agent.harness import Harness, HarnessError
from onboarding_agent.harness.runner import MAX_REVISIONS
from onboarding_agent.models import Decision, SessionState

PROMPT = "Onboard a Python service called payments-ledger for confidential data on Azure"


def test_happy_path_generates_only_after_accept(harness: Harness, ledger: AuditLedger) -> None:
    s = harness.start(PROMPT)
    assert s.state is SessionState.PROPOSED
    assert s.plan is not None
    assert s.artifact is None
    s = harness.decide(s.id, Decision(verdict="accept"))
    assert s.state is SessionState.GENERATED
    assert s.artifact is not None and s.artifact.file_count == len(s.plan.items)
    actions = [e.action for e in ledger.events(s.id)]
    assert actions == ["intent.received", "plan.proposed", "plan.accept", "generation.completed"]
    assert ledger.verify()


def test_clarify_then_propose(harness: Harness) -> None:
    s = harness.start("I need a new project for invoices")
    assert s.state is SessionState.CLARIFYING
    s = harness.answer(s.id, {"language": "python"})
    assert s.state is SessionState.CLARIFYING
    keys = {q.key for q in s.pending_questions}
    assert {"kind", "data_class", "name"} <= keys
    s = harness.answer(s.id, {"kind": "service", "data_class": "internal", "name": "invoice-api"})
    assert s.state is SessionState.PROPOSED


def test_reject_creates_nothing(harness: Harness) -> None:
    s = harness.start(PROMPT)
    s = harness.decide(s.id, Decision(verdict="reject", comment="not now"))
    assert s.state is SessionState.REJECTED and s.artifact is None


def test_revise_changes_spec_and_is_bounded(harness: Harness) -> None:
    s = harness.start(PROMPT)
    s = harness.decide(
        s.id, Decision(verdict="revise", comment="rename", changes={"name": "ledger-api"})
    )
    assert (
        s.state is SessionState.PROPOSED and s.plan is not None and s.plan.spec.name == "ledger-api"
    )
    for _ in range(MAX_REVISIONS - 1):
        s = harness.decide(s.id, Decision(verdict="revise"))
    with pytest.raises(HarnessError, match="revision budget"):
        harness.decide(s.id, Decision(verdict="revise"))


def test_wrong_state_and_unknown_answer_rejected(harness: Harness) -> None:
    s = harness.start(PROMPT)
    with pytest.raises(HarnessError, match="expected clarifying"):
        harness.answer(s.id, {"language": "python"})
    s2 = harness.start("new project please")
    with pytest.raises(HarnessError, match="unexpected answer key"):
        harness.answer(s2.id, {"colour": "blue"})
    with pytest.raises(HarnessError, match="not found"):
        harness.get("nope")


def test_unsupported_language_is_rejected_with_reason(harness: Harness) -> None:
    s = harness.start("Create a Node express api called shop")
    assert s.state is SessionState.REJECTED
    assert "later iteration" in (s.error or "")


def test_prompt_budget(harness: Harness) -> None:
    with pytest.raises(HarnessError):
        harness.start("")
    with pytest.raises(HarnessError):
        harness.start("x" * 5000)


def test_publish_requires_publisher(harness: Harness) -> None:
    s = harness.start(PROMPT)
    s = harness.decide(s.id, Decision(verdict="accept"))
    with pytest.raises(HarnessError, match="not configured"):
        harness.publish(s.id)
