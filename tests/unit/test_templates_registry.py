"""Registry mapping and safe archive extraction."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import httpx
import pytest

from onboarding_agent.models import Language, ProjectKind
from onboarding_agent.templates_registry import (
    TemplateFetcher,
    TemplateFetchError,
    TemplateRegistry,
    TemplateSource,
)


def test_registry_covers_every_python_kind() -> None:
    reg = TemplateRegistry("https://github.com/example/cookiecutter-python", "v1.2.3")
    for kind in ProjectKind:
        src = reg.get(Language.PYTHON, kind)
        assert src.directory == kind.value
        assert src.ref == "v1.2.3"
        assert not src.is_local
    assert reg.languages() == frozenset({Language.PYTHON})
    with pytest.raises(KeyError):
        reg.get(Language.JAVA, ProjectKind.SERVICE)


def _tarball(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_extract_strips_prefix_and_blocks_traversal(tmp_path: Path) -> None:
    good = _tarball(
        {"owner-repo-abc/service/cookiecutter.json": b"{}", "owner-repo-abc/README.md": b"x"}
    )
    TemplateFetcher._extract(good, tmp_path / "t")
    assert (tmp_path / "t" / "service" / "cookiecutter.json").read_bytes() == b"{}"
    bad = _tarball({"owner-repo-abc/../../evil.txt": b"x"})
    with pytest.raises(TemplateFetchError, match="escapes"):
        TemplateFetcher._extract(bad, tmp_path / "u")


def test_fetch_uses_github_tarball_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    payload = _tarball({"o-r-sha/cli/cookiecutter.json": b"{}"})

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=payload)

    real_client = httpx.Client

    def fake_client(**kwargs: object) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "Client", fake_client)
    fetcher = TemplateFetcher(tmp_path / "cache", token="t")  # noqa: S106 - fake token for the mock transport
    src = TemplateSource(
        language=Language.PYTHON,
        kind=ProjectKind.CLI,
        repo="https://github.com/o/r",
        directory="cli",
        ref="v0.1.0",
    )
    root = fetcher.resolve(src)
    assert (root / "cli" / "cookiecutter.json").is_file()
    fetcher.resolve(src)
    assert len(calls) == 1
    assert calls[0].endswith("/repos/o/r/tarball/v0.1.0")


def test_non_github_url_rejected(tmp_path: Path) -> None:
    src = TemplateSource(
        language=Language.PYTHON,
        kind=ProjectKind.CLI,
        repo="https://gitlab.example.com/o/r",
        directory="cli",
    )
    with pytest.raises(TemplateFetchError, match="GitHub"):
        TemplateFetcher(tmp_path).resolve(src)
