"""CLI drives the harness with scripted answers."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from onboarding_agent import cli
from onboarding_agent.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _offline_settings(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    get_settings.cache_clear()


def test_cli_accepts_plan(capsys: pytest.CaptureFixture[str]) -> None:
    answers: Iterator[str] = iter(["accept"])
    code = cli.run(
        "Onboard a Python cli called tidy-up for internal data", reader=lambda _: next(answers)
    )
    assert code == 0 and "Generated" in capsys.readouterr().out


def test_cli_answers_questions_then_rejects(capsys: pytest.CaptureFixture[str]) -> None:
    answers: Iterator[str] = iter(["python", "service", "internal", "invoice-api", "hmm", "reject"])
    code = cli.run("new project for invoices", reader=lambda _: next(answers))
    assert code == 1 and "rejected" in capsys.readouterr().out


def test_main_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "run", lambda prompt, as_json=False: 0)
    assert cli.main(["hello", "--json"]) == 0
