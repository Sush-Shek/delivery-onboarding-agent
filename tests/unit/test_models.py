"""Domain model validation."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from onboarding_agent.models import Decision, Language, Plan, PlanItem, ProjectSpec


def _spec(**kw: object) -> ProjectSpec:
    base: dict[str, object] = {
        "name": "ledger-api",
        "language": Language.PYTHON,
        "description": "a ledger",
    }
    base.update(kw)
    return ProjectSpec(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad", ["Ledger", "ledger_api", "-ledger", "ledger--api", "1ledger", "a" * 60]
)
def test_project_name_rules(bad: str) -> None:
    with pytest.raises(ValidationError):
        _spec(name=bad)


def test_package_name() -> None:
    assert _spec().package_name == "ledger_api"


def test_features_deduplicated_and_lowercased() -> None:
    assert _spec(features=("Redis", "redis", " kafka ")).features == ("redis", "kafka")


@pytest.mark.parametrize("path", ["/etc/passwd", "../x", "a/../../b", "C:/x"])
def test_plan_item_rejects_escaping_paths(path: str) -> None:
    with pytest.raises(ValidationError):
        PlanItem(path=path, purpose="nope here", category="source")


def test_plan_rejects_duplicate_paths() -> None:
    item = PlanItem(path="a.py", purpose="first file", category="source")
    with pytest.raises(ValidationError):
        Plan(
            summary="x" * 12,
            spec=_spec(),
            items=(item, item),
            tools=("t",),
            standards=("s",),
            pipeline_stages=("p",),
        )


def test_decision_changes_bounded() -> None:
    with pytest.raises(ValidationError):
        Decision(verdict="revise", changes={"Bad Key": "x"})
    assert Decision(verdict="accept").verdict == "accept"


@given(st.text(min_size=1, max_size=2000))
def test_decision_comment_any_text(comment: str) -> None:
    assert Decision(verdict="reject", comment=comment).comment == comment


@pytest.mark.parametrize("text", ["{{ 7*7 }}", "a {% if x %} b", "{# c #}"])
def test_description_and_owner_reject_template_syntax(text: str) -> None:
    with pytest.raises(ValidationError):
        _spec(description=text)
    with pytest.raises(ValidationError):
        _spec(owner=text)
