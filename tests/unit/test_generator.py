"""Template-backed generation for every project kind."""

from __future__ import annotations

import tomllib
import zipfile
from pathlib import Path

import pytest

from onboarding_agent.agent.planner import OfflinePlanner
from onboarding_agent.generators import CookiecutterGenerator, GenerationError
from onboarding_agent.models import Language, ProjectKind, ProjectSpec
from onboarding_agent.templates_registry import TemplateFetcher, TemplateRegistry


def _spec(kind: ProjectKind, name: str = "demo-app") -> ProjectSpec:
    return ProjectSpec(
        name=name,
        language=Language.PYTHON,
        kind=kind,
        description="demo project",
        data_class="confidential",
    )  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", list(ProjectKind))
def test_catalogue_matches_generated_files(
    generator: CookiecutterGenerator, planner: OfflinePlanner, kind: ProjectKind
) -> None:
    plan = planner.propose(_spec(kind))
    assert plan.items, "catalogue is empty"
    assert all(i.category for i in plan.items)
    artifact = generator.generate("s1", plan)
    root = Path(artifact.directory)
    produced = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    planned = {i.path for i in plan.items}
    assert planned <= produced
    assert root.name == "demo-app"
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["name"] == "demo-app"
    text = (root / "README.md").read_text(encoding="utf-8")
    assert "{{" not in text
    assert "confidential" in text
    with zipfile.ZipFile(artifact.archive_path) as zf:
        assert len(zf.namelist()) == artifact.file_count
    assert len(artifact.sha256) == 64


def test_template_label_names_repo_and_kind(generator: CookiecutterGenerator) -> None:
    label = generator.template_label(_spec(ProjectKind.CLI))
    assert label.endswith("#main:cli")


def test_missing_template_directory_is_an_error(tmp_path: Path, template_repo: Path) -> None:
    broken = TemplateRegistry(str(tmp_path / "nowhere"), "main")
    gen = CookiecutterGenerator(tmp_path / "out", broken, TemplateFetcher(tmp_path / "c"))
    with pytest.raises(GenerationError, match=r"cookiecutter\.json"):
        gen.catalogue(_spec(ProjectKind.SERVICE))


def test_pre_gen_hook_rejects_bad_slug(generator: CookiecutterGenerator) -> None:
    spec = _spec(ProjectKind.SERVICE).model_copy(update={"name": "ok-name"})
    object.__setattr__(spec, "name", "Bad_Name")  # bypass validation to reach the template hook
    with pytest.raises(GenerationError, match="bake failed"):
        generator.catalogue(spec)
