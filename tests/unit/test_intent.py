"""Intent inference."""

from __future__ import annotations

from onboarding_agent.agent.intent import infer_intent, normalise_name
from onboarding_agent.models import DataClass, Language, ProjectKind


def test_full_prompt_needs_no_questions() -> None:
    d = infer_intent("Onboard a Python service called payments-ledger for confidential data")
    assert d.is_complete()
    spec = d.to_spec()
    assert spec.name == "payments-ledger"
    assert spec.language is Language.PYTHON
    assert spec.kind is ProjectKind.SERVICE
    assert spec.data_class is DataClass.CONFIDENTIAL


def test_missing_language_asks() -> None:
    d = infer_intent("I want to start a new project for invoices")
    assert [q.key for q in d.questions] == ["language"]


def test_unsupported_language_flagged() -> None:
    d = infer_intent("Create a Java spring service named billing")
    assert d.unsupported_language is Language.JAVA
    assert not d.is_complete()


def test_answers_fill_gaps() -> None:
    d = infer_intent(
        "start something in python",
        {"kind": "cli", "data_class": "internal", "name": "Invoice Tool"},
    )
    assert d.is_complete()
    assert d.to_spec().name == "invoice-tool"


def test_inferred_name_when_user_delegates() -> None:
    d = infer_intent(
        "python worker that processes invoices nightly",
        {"name": "let the agent infer it", "data_class": "internal"},
    )
    assert d.is_complete()
    assert d.to_spec().name.startswith("worker-")


def test_normalise_name() -> None:
    assert normalise_name("My Cool Service!") == "my-cool-service"
    assert normalise_name("123") is None


def test_description_strips_template_delimiters() -> None:
    d = infer_intent(
        "Onboard a Python service called safe-svc with {{ 7*7 }} in the text for internal data"
    )
    assert "{{" not in d.description
    assert d.to_spec().description.startswith("Onboard a Python service")
