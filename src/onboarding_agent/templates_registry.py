"""Registry of Cookiecutter templates per language and project kind, and their fetcher.

The agent does not carry templates of its own. Each (language, kind) pair maps to a
template repository, a sub-directory inside it and a pinned ref. Adding a language
means adding entries here (and a template repository with its own verification
pipeline); nothing else in the agent changes.

Templates are fetched as source archives over HTTPS (no ``git`` needed in the
runtime image), verified to extract only inside the cache, and reused for the
lifetime of the cache directory. A local directory can be given instead of a URL,
which is what tests and air-gapped development use.
"""

from __future__ import annotations

import io
import re
import tarfile
import threading
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, Field

from onboarding_agent.logging_config import get_logger
from onboarding_agent.models import Language, ProjectKind

_log = get_logger(__name__)
_GITHUB_RE = re.compile(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
_SAFE_REF = re.compile(r"^[\w./-]{1,100}$")


class TemplateSource(BaseModel):
    """Where one template lives."""

    model_config = ConfigDict(frozen=True)

    language: Language
    kind: ProjectKind
    repo: str = Field(description="GitHub repository URL or a local directory")
    directory: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,40}$")
    ref: str = Field(default="main", pattern=_SAFE_REF.pattern)

    @property
    def is_local(self) -> bool:
        """True when ``repo`` is a path on this machine."""
        return not self.repo.startswith(("https://", "http://"))

    @property
    def label(self) -> str:
        """Human-readable identity, recorded in plans and audit records."""
        return f"{self.repo}#{self.ref}:{self.directory}"


class TemplateRegistry:
    """Maps (language, kind) to a :class:`TemplateSource`."""

    def __init__(self, python_repo: str, python_ref: str) -> None:
        """Build the registry for the templates known to this release.

        Args:
            python_repo: Repository URL or local path of ``cookiecutter-python``.
            python_ref: Tag, branch or commit to use from that repository.
        """
        self._sources: dict[tuple[Language, ProjectKind], TemplateSource] = {
            (Language.PYTHON, kind): TemplateSource(
                language=Language.PYTHON,
                kind=kind,
                repo=python_repo,
                directory=kind.value,
                ref=python_ref,
            )
            for kind in ProjectKind
        }

    def get(self, language: Language, kind: ProjectKind) -> TemplateSource:
        """Return the template for the pair or raise :class:`KeyError`."""
        return self._sources[(language, kind)]

    def languages(self) -> frozenset[Language]:
        """Languages with at least one template."""
        return frozenset(lang for lang, _ in self._sources)


class TemplateFetchError(RuntimeError):
    """The template repository could not be fetched or is malformed."""


class TemplateFetcher:
    """Resolves a :class:`TemplateSource` to a local directory, downloading once per ref."""

    def __init__(self, cache_dir: Path, token: str | None = None, timeout: float = 60.0) -> None:
        """Cache archives under ``cache_dir``; ``token`` lets private repositories be fetched."""
        self._cache = cache_dir
        self._token = token
        self._timeout = timeout
        self._lock = threading.Lock()

    def resolve(self, source: TemplateSource) -> Path:
        """Return the local root of the template repository for ``source``."""
        if source.is_local:
            root = Path(source.repo).resolve()
            if not (root / source.directory / "cookiecutter.json").is_file():
                msg = f"no cookiecutter.json under {root / source.directory}"
                raise TemplateFetchError(msg)
            return root
        match = _GITHUB_RE.match(source.repo)
        if match is None:
            msg = "only GitHub repository URLs or local paths are supported"
            raise TemplateFetchError(msg)
        owner, repo = match.groups()
        target = self._cache / f"{owner}-{repo}-{source.ref.replace('/', '_')}"
        with self._lock:
            if not (target / source.directory / "cookiecutter.json").is_file():
                self._download(owner, repo, source.ref, target)
        if not (target / source.directory / "cookiecutter.json").is_file():
            msg = f"template directory {source.directory} not found in {source.repo}@{source.ref}"
            raise TemplateFetchError(msg)
        return target

    def _download(self, owner: str, repo: str, ref: str, target: Path) -> None:
        url = f"https://api.github.com/repos/{owner}/{repo}/tarball/{ref}"
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        _log.info("templates.fetch", repo=f"{owner}/{repo}", ref=ref)
        try:
            with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
                response = client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            msg = f"template download failed: {type(exc).__name__}"
            raise TemplateFetchError(msg) from exc
        if not response.is_success:
            msg = f"template download returned {response.status_code}"
            raise TemplateFetchError(msg)
        target.mkdir(parents=True, exist_ok=True)
        self._extract(response.content, target)

    @staticmethod
    def _extract(data: bytes, target: Path) -> None:
        """Extract a GitHub tarball (single top-level folder) into ``target`` safely."""
        root = target.resolve()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for member in tar.getmembers():
                parts = Path(member.name).parts[1:]  # drop the "<owner>-<repo>-<sha>/" prefix
                if not parts or member.issym() or member.islnk():
                    continue
                dest = (root / Path(*parts)).resolve()
                if not dest.is_relative_to(root):
                    msg = "archive member escapes the cache directory"
                    raise TemplateFetchError(msg)
                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                extracted = tar.extractfile(member)
                if extracted is not None:
                    dest.write_bytes(extracted.read())
