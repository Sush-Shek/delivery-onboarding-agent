"""Shared fixtures: hermetic settings, a minimal local template repository, offline planner."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault(
    "APP_ENV", "test"
)  # keep the module-level app quiet (no console span exporter)
os.environ.setdefault("AGENT_OFFLINE", "true")

from onboarding_agent.agent.planner import OfflinePlanner
from onboarding_agent.audit import AuditLedger
from onboarding_agent.config import Settings
from onboarding_agent.generators import CookiecutterGenerator
from onboarding_agent.harness import Harness, SessionStore
from onboarding_agent.main import create_app
from onboarding_agent.templates_registry import TemplateFetcher, TemplateRegistry

KINDS = ("service", "cli", "worker", "library")


def make_mini_template_repo(root: Path) -> Path:
    """Write a tiny but real Cookiecutter repository with one template per kind.

    It mirrors the layout of cookiecutter-python (``<kind>/cookiecutter.json`` and a
    ``{{cookiecutter.project_slug}}`` directory) so the generator is exercised end to end
    without network access. The real templates are covered by the ``templates`` marker.
    """
    for kind in KINDS:
        tdir = root / kind
        proj = tdir / "{{cookiecutter.project_slug}}"
        (proj / "src" / "{{cookiecutter.package_name}}").mkdir(parents=True)
        (proj / "tests").mkdir()
        (tdir / "cookiecutter.json").write_text(
            json.dumps(
                {
                    "project_name": "Sample",
                    "project_slug": "{{ cookiecutter.project_name|lower|replace(' ', '-') }}",
                    "package_name": "{{ cookiecutter.project_slug|replace('-', '_') }}",
                    "description": "sample",
                    "owner": "platform-team",
                    "data_class": ["internal", "public", "confidential", "restricted"],
                    "python_version": ["3.12", "3.13"],
                    "github_owner": "example",
                    "_template_version": "0.0.1",
                }
            ),
            encoding="utf-8",
        )
        (proj / "pyproject.toml").write_text(
            '[project]\nname = "{{ cookiecutter.project_slug }}"\nversion = "0.1.0"\n'
            'requires-python = ">={{ cookiecutter.python_version }}"\n',
            encoding="utf-8",
        )
        (proj / "README.md").write_text(
            "# {{ cookiecutter.project_slug }}\n\n"
            "{{ cookiecutter.description }} ({{ cookiecutter.data_class }})\n",
            encoding="utf-8",
        )
        (proj / "src" / "{{cookiecutter.package_name}}" / "__init__.py").write_text(
            '"""{{ cookiecutter.project_slug }}."""\n', encoding="utf-8"
        )
        (proj / "tests" / "test_smoke.py").write_text(
            "def test_ok() -> None:\n    assert True\n", encoding="utf-8"
        )
        extra = {
            "service": "Dockerfile",
            "worker": "Dockerfile",
            "cli": ".github/workflows/release.yml",
            "library": "docs/STANDARDS.md",
        }[kind]
        (proj / extra).parent.mkdir(parents=True, exist_ok=True)
        (proj / extra).write_text(
            f"# {kind} marker for {{{{ cookiecutter.project_slug }}}}\n", encoding="utf-8"
        )
        hooks = tdir / "hooks"
        hooks.mkdir()
        (hooks / "pre_gen_project.py").write_text(
            'import re, sys\nslug = "{{ cookiecutter.project_slug }}"\n'
            'if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", slug):\n'
            '    print("invalid slug", slug); sys.exit(1)\n',
            encoding="utf-8",
        )
    return root


@pytest.fixture(scope="session")
def template_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Local template repository used by every test unless TEMPLATE_PYTHON_REPO is set."""
    configured = os.environ.get("TEMPLATE_PYTHON_REPO")
    if configured and Path(configured).is_dir():
        return Path(configured)
    return make_mini_template_repo(tmp_path_factory.mktemp("cookiecutter-python"))


@pytest.fixture
def settings(tmp_path: Path, template_repo: Path) -> Settings:
    """Settings that never read .env and never call the API."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="test",
        agent_offline=True,
        audit_log_path=tmp_path / "audit.jsonl",
        workspace_root=tmp_path / "generated",
        template_python_repo=str(template_repo),
        template_cache_dir=tmp_path / "tcache",
    )


@pytest.fixture
def ledger(tmp_path: Path) -> AuditLedger:
    return AuditLedger(tmp_path / "audit.jsonl", mirror_to_log=False)


@pytest.fixture
def generator(tmp_path: Path, template_repo: Path) -> CookiecutterGenerator:
    registry = TemplateRegistry(str(template_repo), "main")
    return CookiecutterGenerator(
        tmp_path / "generated", registry, TemplateFetcher(tmp_path / "tcache")
    )


@pytest.fixture
def planner(generator: CookiecutterGenerator) -> OfflinePlanner:
    return OfflinePlanner(generator.catalogue, generator.template_label)


@pytest.fixture
def harness(
    ledger: AuditLedger, generator: CookiecutterGenerator, planner: OfflinePlanner
) -> Harness:
    return Harness(
        store=SessionStore(ttl_seconds=600), planner=planner, generator=generator, ledger=ledger
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))
