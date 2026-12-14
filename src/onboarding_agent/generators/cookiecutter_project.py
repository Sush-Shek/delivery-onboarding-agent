"""Generate projects from the Cookiecutter templates in the registry.

The template repository, not the agent and not the model, decides what a project
contains. The same bake is used twice: a dry run at proposal time produces the
file catalogue the user reviews, and the real run after acceptance produces the
project. Output is confined to the workspace, archived and hashed.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from cookiecutter.exceptions import CookiecutterException
from cookiecutter.main import cookiecutter

from onboarding_agent.logging_config import get_logger
from onboarding_agent.models import GeneratedArtifact, Plan, PlanItem, ProjectSpec
from onboarding_agent.standards import categorise, purpose_of
from onboarding_agent.telemetry import get_tracer
from onboarding_agent.templates_registry import (
    TemplateFetcher,
    TemplateFetchError,
    TemplateRegistry,
)

_log = get_logger(__name__)
_tracer = get_tracer(__name__)
MAX_FILES = 300
_PROVENANCE = ".template-provenance.json"


class GenerationError(RuntimeError):
    """A project could not be generated from its template."""


class CookiecutterGenerator:
    """Bakes templates under ``workspace_root/<session>/<project>``."""

    def __init__(
        self, workspace_root: Path, registry: TemplateRegistry, fetcher: TemplateFetcher
    ) -> None:
        """Create the generator writing into ``workspace_root``."""
        self._root = workspace_root.resolve()
        self._registry = registry
        self._fetcher = fetcher
        self._config = self._root / ".cookiecutter" / "config.yaml"

    # ------------------------------------------------------------ catalogue
    def catalogue(self, spec: ProjectSpec) -> tuple[PlanItem, ...]:
        """Dry-run the template for ``spec`` and list the files it would create."""
        with tempfile.TemporaryDirectory(prefix="plan-", dir=self._scratch()) as tmp:
            project = self._bake(spec, Path(tmp))
            files = sorted(
                p.relative_to(project).as_posix()
                for p in project.rglob("*")
                if p.is_file() and p.name != _PROVENANCE
            )
        if not files:
            msg = "template produced no files"
            raise GenerationError(msg)
        if len(files) > MAX_FILES:
            msg = f"template produced more than {MAX_FILES} files"
            raise GenerationError(msg)
        return tuple(
            PlanItem(path=f, category=categorise(f), purpose=purpose_of(f, spec.package_name))
            for f in files
        )

    def template_label(self, spec: ProjectSpec) -> str:
        """Identity of the template a spec resolves to (repo, ref, directory)."""
        return self._registry.get(spec.language, spec.kind).label

    # ------------------------------------------------------------ generate
    def generate(self, session_id: str, plan: Plan) -> GeneratedArtifact:
        """Bake the accepted plan's template and return where the files and archive are."""
        parent = self._root / session_id
        if not parent.resolve().is_relative_to(self._root):
            msg = "target escapes the workspace"
            raise GenerationError(msg)
        target = parent / plan.spec.name
        if target.exists():
            shutil.rmtree(target)
        parent.mkdir(parents=True, exist_ok=True)
        with _tracer.start_as_current_span("generator.bake") as span:
            span.set_attribute("project.name", plan.spec.name)
            span.set_attribute("template", self.template_label(plan.spec))
            project = self._bake(plan.spec, parent)
            archive = self._archive(project)
        count = sum(1 for p in project.rglob("*") if p.is_file())
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        _log.info("generator.done", files=count, archive=str(archive))
        return GeneratedArtifact(
            directory=str(project), archive_path=str(archive), file_count=count, sha256=digest
        )

    # -------------------------------------------------------------- helpers
    def _bake(self, spec: ProjectSpec, output_dir: Path) -> Path:
        source = self._registry.get(spec.language, spec.kind)
        try:
            root = self._fetcher.resolve(source)
        except TemplateFetchError as exc:
            raise GenerationError(str(exc)) from exc
        context: dict[str, Any] = {
            "project_name": spec.name,
            "project_slug": spec.name,
            "package_name": spec.package_name,
            "description": spec.description.replace("\n", " ")[:300],
            "owner": spec.owner,
            "data_class": spec.data_class.value,
            "python_version": spec.python_version,
        }
        self._ensure_config()
        try:
            produced = cookiecutter(
                str(root),
                directory=source.directory,
                no_input=True,
                extra_context=context,
                output_dir=str(output_dir),
                overwrite_if_exists=True,
                config_file=str(self._config),
            )
        except CookiecutterException as exc:
            _log.warning("generator.bake_failed", error=type(exc).__name__)
            msg = f"template bake failed: {type(exc).__name__}"
            raise GenerationError(msg) from exc
        project = Path(produced).resolve()
        if not project.is_relative_to(output_dir.resolve()):
            msg = "template wrote outside the output directory"
            raise GenerationError(msg)
        return project

    def _ensure_config(self) -> None:
        """Keep Cookiecutter's own caches inside the workspace (read-only root filesystems)."""
        if self._config.exists():
            return
        self._config.parent.mkdir(parents=True, exist_ok=True)
        base = self._config.parent.as_posix()
        self._config.write_text(
            f"cookiecutters_dir: {base}/cookiecutters\nreplay_dir: {base}/replay\n",
            encoding="utf-8",
        )

    def _scratch(self) -> str:
        scratch = self._root / ".scratch"
        scratch.mkdir(parents=True, exist_ok=True)
        return str(scratch)

    @staticmethod
    def _archive(project: Path) -> Path:
        archive = project.with_suffix(".zip")
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file in sorted(p for p in project.rglob("*") if p.is_file()):
                zf.write(file, file.relative_to(project.parent).as_posix())
        return archive
