"""Terminal front end: the same harness, driven interactively.

``onboarding-agent "Onboard a Python service called ledger"`` walks through
questions, shows the plan, and asks for accept / revise / reject.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence

from onboarding_agent.config import get_settings
from onboarding_agent.logging_config import configure_logging
from onboarding_agent.main import build_harness
from onboarding_agent.models import Decision, Session, SessionState


def _ask(prompt: str, reader: Callable[[str], str]) -> str:
    return reader(prompt).strip()


def _print_plan(session: Session) -> None:
    plan = session.plan
    if plan is None:
        return
    print(f"\nPlan ({plan.source}) for {plan.spec.name}\n{plan.summary}\n")  # noqa: T201
    for item in plan.items:
        print(f"  {item.path:<48} {item.category:<10} {item.purpose}")  # noqa: T201
    if plan.risks:
        print("\nRisks:")  # noqa: T201
        for risk in plan.risks:
            print(f"  - {risk}")  # noqa: T201


def run(prompt: str, reader: Callable[[str], str] = input, *, as_json: bool = False) -> int:
    """Drive one session to completion. Returns an exit code."""
    settings = get_settings()
    configure_logging("WARNING", json_output=False)
    harness, _ = build_harness(settings)
    session = harness.start(prompt, actor="cli-user")
    while session.state is SessionState.CLARIFYING:
        answers: dict[str, str] = {}
        for q in session.pending_questions:
            options = " / ".join(q.options)
            answers[q.key] = _ask(f"{q.text} [{options}]: ", reader)
        session = harness.answer(session.id, answers, actor="cli-user")
    while session.state is SessionState.PROPOSED:
        _print_plan(session)
        verdict = _ask("accept / revise / reject: ", reader).lower()
        if verdict not in {"accept", "revise", "reject"}:
            continue
        comment = _ask("comment (optional): ", reader) if verdict == "revise" else ""
        session = harness.decide(
            session.id, Decision(verdict=verdict, comment=comment), actor="cli-user"
        )
    if as_json:
        print(session.model_dump_json(indent=2))  # noqa: T201
    elif session.artifact:
        print(f"\nGenerated {session.artifact.file_count} files in {session.artifact.directory}")  # noqa: T201
        print(f"Archive: {session.artifact.archive_path}")  # noqa: T201
    else:
        print(f"\nSession ended: {session.state.value}. {session.error or ''}")  # noqa: T201
    return 0 if session.state in {SessionState.GENERATED, SessionState.PUBLISHED} else 1


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and run."""
    parser = argparse.ArgumentParser(
        prog="onboarding-agent", description="Intent-driven project onboarding."
    )
    parser.add_argument("prompt", help="what you want to do, in plain language")
    parser.add_argument("--json", action="store_true", help="print the final session as JSON")
    ns = parser.parse_args(argv)
    try:
        return run(ns.prompt, as_json=ns.json)
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)  # noqa: T201
        return 2


if __name__ == "__main__":
    sys.exit(main())
