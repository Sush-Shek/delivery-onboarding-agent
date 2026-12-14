"""Template rendering for every project kind."""

from __future__ import annotations

import tomllib
import zipfile
from pathlib import Path

import pytest

from onboarding_agent.agent.planner import OfflinePlanner
from onboarding_agent.generators import GenerationError, ProjectGenerator
from onboarding_agent.models import Language, PlanItem, ProjectKind, ProjectSpec


@pytest.mark.parametrize("kind", list(ProjectKind))
def test_every_kind_renders_all_planned_files(tmp_path: Path, kind: ProjectKind) -> None:
    spec = ProjectSpec(
        name="demo-app",
        language=Language.PYTHON,
        kind=kind,
        description="demo project",
        data_class="confidential",
    )  # type: ignore[arg-type]
    plan = OfflinePlanner().propose(spec)
    artifact = ProjectGenerator(tmp_path).generate("s1", plan)
    root = Path(artifact.directory)
    for item in plan.items:
        assert (root / item.path).is_file(), item.path
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["name"] == "demo-app"
    assert "{{" not in (root / "README.md").read_text(encoding="utf-8")
    with zipfile.ZipFile(artifact.archive_path) as zf:
        assert len(zf.namelist()) == artifact.file_count
    assert len(artifact.sha256) == 64


def test_generated_sources_compile(tmp_path: Path) -> None:
    spec = ProjectSpec(
        name="svc", language=Language.PYTHON, kind=ProjectKind.SERVICE, description="compile me"
    )
    artifact = ProjectGenerator(tmp_path).generate("s2", OfflinePlanner().propose(spec))
    for py in Path(artifact.directory).rglob("*.py"):
        compile(py.read_text(encoding="utf-8"), str(py), "exec")


def test_missing_template_is_an_error(tmp_path: Path) -> None:
    spec = ProjectSpec(name="svc", language=Language.PYTHON, description="x marks")
    plan = OfflinePlanner().propose(spec)
    bad = plan.model_copy(
        update={"items": (PlanItem(path="nope.txt", purpose="no template", category="docs"),)}
    )
    with pytest.raises(GenerationError, match="no template"):
        ProjectGenerator(tmp_path).generate("s3", bad)
