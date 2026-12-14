"""The Python project standard as data.

The tool set, the rules and the pipeline stages are listed here for the plan the
user reviews; the files themselves come from the Cookiecutter template repository,
which carries its own verification pipeline. ``docs/PYTHON_STANDARDS.md`` is the
human-readable version of the same list.
"""

from __future__ import annotations

import fnmatch

TOOLS: tuple[str, ...] = (
    "uv (dependency and environment manager, locked)",
    "Ruff (lint and format, strict rule set)",
    "mypy --strict (static types, pydantic plugin)",
    "pytest + pytest-cov (coverage gate 85%) + Hypothesis",
    "Bandit (SAST) + pip-audit (dependency CVEs)",
    "Gitleaks (secrets) + Trivy (filesystem and image) + Hadolint",
    "Checkov (Terraform and Helm) + helm lint + terraform validate",
    "Syft (CycloneDX SBOM) + cosign (image signing)",
    "pre-commit (same gates locally)",
    "structlog JSON logging + OpenTelemetry (OTLP)",
    "Docker multi-stage, non-root, read-only root filesystem",
    "Helm chart with HPA, PDB, NetworkPolicy, workload identity",
    "Terraform azurerm (AKS, ACR, Key Vault, Log Analytics, App Insights)",
    "GitHub Actions (GitLab CI mirror included)",
)

STANDARDS: tuple[str, ...] = (
    "src layout; package name equals project name with underscores",
    "Python 3.12; type annotations on every public function; Google docstrings",
    "Validate every input and output with Pydantic models; no untyped dicts across boundaries",
    "No secrets in code or config files; secrets arrive through environment from Key Vault",
    "Structured JSON logs with trace and request correlation; never log secrets or personal data",
    "Every HTTP service exposes /healthz and /readyz and emits OpenTelemetry spans",
    "Errors are typed exceptions handled at the boundary; no bare except; no silent failure",
    "Cyclomatic complexity per function at most 10 (radon rank B); maintainability index at least 20 (radon rank A)",
    "Docstring coverage at least 90%; no dead code (vulture 80%); no print or debugger calls",
    "Tests mirror the source tree; unit tests are hermetic; integration tests are marked",
    "Conventional commits; signed, tagged releases; SBOM published with every image",
    "Container runs as non-root with dropped capabilities; images pinned and scanned",
    "Infrastructure as code only; no manual changes in Azure; one Terraform workspace per environment",
    "Deployment through the pipeline only, environment by environment, with approvals before prod",
)

PIPELINE_STAGES: tuple[str, ...] = (
    "lint (ruff check, ruff format --check)",
    "typecheck (mypy --strict)",
    "test (pytest, coverage >= 85%, junit report)",
    "clean-code (radon, vulture, interrogate, forbidden calls)",
    "sast (bandit) and dependency audit (pip-audit)",
    "secrets scan (gitleaks)",
    "container build, hadolint, trivy image scan, sbom, cosign sign",
    "iac scan (checkov, terraform validate, helm lint)",
    "deploy dev (helm --atomic) and smoke test",
    "deploy test and integration tests",
    "deploy prod after approval and post-deploy verification",
)


_CATEGORY_RULES: tuple[tuple[str, str], ...] = (
    (".github/*", "ci"),
    (".gitlab-ci.yml", "ci"),
    ("Dockerfile", "container"),
    (".dockerignore", "container"),
    ("deploy/*", "deploy"),
    ("infra/*", "infra"),
    ("tests/*", "tests"),
    ("src/*", "source"),
    ("docs/*", "docs"),
    ("README.md", "docs"),
    ("SECURITY.md", "security"),
    (".gitleaks.toml", "security"),
    ("scripts/*", "quality"),
    (".pre-commit-config.yaml", "quality"),
)

_PURPOSES: tuple[tuple[str, str], ...] = (
    (
        "pyproject.toml",
        "Project metadata, dependencies and tool configuration (ruff, mypy, pytest, coverage, bandit).",
    ),
    ("README.md", "How to run, test and deploy the project; links to the standards."),
    (
        "docs/STANDARDS.md",
        "The Python standards this project follows, with the enforcing tool for each rule.",
    ),
    (
        ".gitignore",
        "Ignore virtual environments, caches, build output, local env files and Terraform state.",
    ),
    (".env.example", "Documented environment variables; secrets left empty."),
    (".pre-commit-config.yaml", "Local hooks mirroring the CI gates."),
    ("src/*/__init__.py", "Package marker and version."),
    ("src/*/config.py", "Typed settings loaded from the environment."),
    ("src/*/logging_config.py", "structlog JSON logging with trace correlation."),
    ("src/*/telemetry.py", "OpenTelemetry tracer provider and OTLP export."),
    ("src/*/main.py", "FastAPI application factory with health endpoints and telemetry."),
    ("src/*/api/routes.py", "Versioned API routes with validated request and response models."),
    ("src/*/api/schemas.py", "Pydantic request and response schemas."),
    ("src/*/cli.py", "Argument parsing with validated options and exit codes."),
    ("src/*/worker.py", "Graceful worker loop with health file and backoff."),
    ("src/*/core.py", "Public API of the library with validated inputs."),
    ("tests/conftest.py", "Shared fixtures."),
    ("tests/unit/test_config.py", "Settings validation tests."),
    ("tests/unit/test_logging.py", "Logging and telemetry wiring tests."),
    ("tests/unit/test_api.py", "Endpoint tests with the FastAPI test client."),
    ("tests/integration/test_smoke.py", "Smoke tests run against a deployed environment."),
    (
        "scripts/clean_code_check.py",
        "Complexity, dead code, docstring coverage and forbidden-call gate.",
    ),
    (".github/workflows/ci.yml", "Quality and security gates on every pull request and push."),
    (".github/workflows/cd.yml", "Build, scan, sign and deploy to dev, test and prod."),
    (".github/workflows/release.yml", "Build and publish on tags."),
    (".gitlab-ci.yml", "GitLab mirror of the same stages for the target forge."),
    ("SECURITY.md", "Vulnerability reporting and supported versions."),
    (".gitleaks.toml", "Secret scanning configuration."),
    ("CODEOWNERS", "Review ownership for the owning team."),
    ("Dockerfile", "Multi-stage, non-root, pinned base image, health check."),
    (".dockerignore", "Keep the build context small and free of secrets."),
    ("deploy/helm/Chart.yaml", "Helm chart metadata."),
    (
        "deploy/helm/values.yaml",
        "Default values: image, resources, probes, security context, autoscaling.",
    ),
    ("deploy/helm/values-*.yaml", "Per-environment overrides."),
    ("deploy/helm/templates/*", "Hardened Kubernetes manifests rendered by Helm."),
    ("infra/terraform/*.tf", "Azure resources for the project, one workspace per environment."),
    ("infra/terraform/env/*.tfvars", "Per-environment sizing and hardening."),
    (".template-provenance.json", "Which template, version and inputs produced this project."),
)


def categorise(path: str) -> str:
    """Return the plan category for a generated file path."""
    for pattern, category in _CATEGORY_RULES:
        if fnmatch.fnmatch(path, pattern):
            return category
    return "config"


def purpose_of(path: str, package_name: str) -> str:
    """Return a one-sentence purpose for a generated file path."""
    normalised = path.replace(f"src/{package_name}/", "src/*/")
    for pattern, purpose in _PURPOSES:
        if fnmatch.fnmatch(normalised, pattern):
            return purpose
    return f"Part of the {categorise(path)} set defined by the template."
