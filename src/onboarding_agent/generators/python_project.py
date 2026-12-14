"""Render an accepted plan into a Python project on disk.

Generation is template-driven and deterministic: the model never writes
code. Every path in the plan maps to a Jinja template under
``templates/python``; the template name is the plan path with the package
directory replaced by ``__pkg__``. Templates use ``<< >>`` and ``<% %>``
delimiters so that Helm ``{{ }}`` and GitHub Actions ``${{ }}`` pass through
untouched. Output is confined to the workspace root, archived, and hashed.
"""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateNotFound

from onboarding_agent import __version__
from onboarding_agent.logging_config import get_logger
from onboarding_agent.models import GeneratedArtifact, Plan
from onboarding_agent.telemetry import get_tracer

_log = get_logger(__name__)
_tracer = get_tracer(__name__)
_TEMPLATES = Path(__file__).parent / "templates" / "python"
MAX_FILES = 200


class GenerationError(RuntimeError):
    """A plan could not be rendered."""


class ProjectGenerator:
    """Renders plans under ``workspace_root/<session>/<project>``."""

    def __init__(self, workspace_root: Path, templates: Path = _TEMPLATES) -> None:
        """Create the generator writing into ``workspace_root``."""
        self._root = workspace_root.resolve()
        self._env = Environment(  # noqa: S701 # nosec B701 - renders source files, not HTML
            loader=FileSystemLoader(str(templates)),
            undefined=StrictUndefined,
            keep_trailing_newline=True,
            variable_start_string="<<",
            variable_end_string=">>",
            block_start_string="<%",
            block_end_string="%>",
            comment_start_string="<#",
            comment_end_string="#>",
        )

    def generate(self, session_id: str, plan: Plan) -> GeneratedArtifact:
        """Render ``plan`` and return where the files and archive are."""
        if len(plan.items) > MAX_FILES:
            msg = f"plan has more than {MAX_FILES} files"
            raise GenerationError(msg)
        target = self._root / session_id / plan.spec.name
        if not target.is_relative_to(self._root):
            msg = "target escapes the workspace"
            raise GenerationError(msg)
        if target.exists():
            shutil.rmtree(target)
        context = self._context(plan)
        with _tracer.start_as_current_span("generator.render") as span:
            span.set_attribute("project.name", plan.spec.name)
            for item in plan.items:
                self._render_one(target, item.path, plan.spec.package_name, context)
            archive = self._archive(target)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        _log.info("generator.done", files=len(plan.items), archive=str(archive))
        return GeneratedArtifact(
            directory=str(target),
            archive_path=str(archive),
            file_count=len(plan.items),
            sha256=digest,
        )

    def _render_one(self, target: Path, rel_path: str, pkg: str, context: dict[str, Any]) -> None:
        out = (target / rel_path).resolve()
        if not out.is_relative_to(target):
            msg = f"path escapes the project: {rel_path}"
            raise GenerationError(msg)
        template_name = rel_path.replace(f"src/{pkg}/", "src/__pkg__/")
        try:
            template = self._env.get_template(template_name + ".j2")
        except TemplateNotFound as exc:
            msg = f"no template for {rel_path}"
            raise GenerationError(msg) from exc
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(template.render(**context), encoding="utf-8", newline="\n")

    @staticmethod
    def _context(plan: Plan) -> dict[str, Any]:
        spec = plan.spec
        return {
            "name": spec.name,
            "pkg": spec.package_name,
            "kind": spec.kind.value,
            "description": spec.description,
            "owner": spec.owner,
            "data_class": spec.data_class.value,
            "python_version": spec.python_version,
            "features": list(spec.features),
            "tools": list(plan.tools),
            "standards": list(plan.standards),
            "pipeline_stages": list(plan.pipeline_stages),
            "generator_version": __version__,
            "private_networking": spec.data_class.value in {"confidential", "restricted"},
        }

    @staticmethod
    def _archive(target: Path) -> Path:
        archive = target.with_suffix(".zip")
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file in sorted(p for p in target.rglob("*") if p.is_file()):
                zf.write(file, file.relative_to(target.parent).as_posix())
        return archive
