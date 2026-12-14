"""Bake every kind from the real cookiecutter-python repository.

Run with ``TEMPLATE_PYTHON_REPO`` pointing at a checkout (or a GitHub URL) and
``-m templates``. CI checks the template repository out next to this one.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

import pytest

from onboarding_agent.agent.planner import OfflinePlanner
from onboarding_agent.generators import CookiecutterGenerator
from onboarding_agent.models import Language, ProjectKind, ProjectSpec
from onboarding_agent.templates_registry import TemplateFetcher, TemplateRegistry

pytestmark = pytest.mark.templates
REPO = os.environ.get("TEMPLATE_PYTHON_REPO", "")
REF = os.environ.get("TEMPLATE_PYTHON_REF", "main")
EXPECTED_COMMON = {
    "pyproject.toml",
    "README.md",
    "docs/STANDARDS.md",
    ".pre-commit-config.yaml",
    "scripts/clean_code_check.py",
    ".github/workflows/ci.yml",
    ".gitlab-ci.yml",
    "SECURITY.md",
    ".gitleaks.toml",
    "tests/unit/test_config.py",
    ".template-provenance.json",
}
EXPECTED_BY_KIND = {
    ProjectKind.SERVICE: {
        "Dockerfile",
        "deploy/helm/Chart.yaml",
        "infra/terraform/main.tf",
        ".github/workflows/cd.yml",
    },
    ProjectKind.CLI: {".github/workflows/release.yml"},
    ProjectKind.WORKER: {"Dockerfile", "deploy/helm/Chart.yaml"},
    ProjectKind.LIBRARY: {".github/workflows/release.yml"},
}


@pytest.mark.skipif(not REPO, reason="TEMPLATE_PYTHON_REPO not set")
@pytest.mark.parametrize("kind", list(ProjectKind))
def test_real_template_bakes_and_matches_catalogue(tmp_path: Path, kind: ProjectKind) -> None:
    generator = CookiecutterGenerator(
        tmp_path / "out", TemplateRegistry(REPO, REF), TemplateFetcher(tmp_path / "c")
    )
    spec = ProjectSpec(
        name="sample-" + kind.value,
        language=Language.PYTHON,
        kind=kind,
        description="sample",
        data_class="confidential",
    )  # type: ignore[arg-type]
    plan = OfflinePlanner(generator.catalogue, generator.template_label).propose(spec)
    artifact = generator.generate("s", plan)
    root = Path(artifact.directory)
    produced = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    assert produced >= EXPECTED_COMMON, EXPECTED_COMMON - produced
    assert EXPECTED_BY_KIND[kind] <= produced, EXPECTED_BY_KIND[kind] - produced
    assert {i.path for i in plan.items} | {".template-provenance.json"} == produced
    for file in root.rglob("*"):
        if file.is_file() and file.suffix in {".py", ".toml", ".md", ".yml", ".yaml", ".tf"}:
            assert "{{ cookiecutter" not in file.read_text(encoding="utf-8"), file
    pkg = spec.package_name
    assert (
        tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["name"]
        == spec.name
    )
    assert (root / "src" / pkg / "__init__.py").is_file()
