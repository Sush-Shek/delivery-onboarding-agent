"""The Python project standard as data.

This module is the single source of truth for what a generated Python project
contains: the tool set, the rules, the pipeline stages and the file catalogue.
``docs/PYTHON_STANDARDS.md`` is the human-readable version of the same list.
"""

from __future__ import annotations

from onboarding_agent.models import PlanItem, ProjectKind, ProjectSpec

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


def planned_items(spec: ProjectSpec) -> tuple[PlanItem, ...]:
    """Return the file catalogue the generator will produce for ``spec``."""
    pkg = spec.package_name
    items: list[PlanItem] = [
        PlanItem(
            path="pyproject.toml",
            category="config",
            purpose="Project metadata, dependencies and tool configuration (ruff, mypy, pytest, coverage, bandit).",
        ),
        PlanItem(
            path="README.md",
            category="docs",
            purpose="How to run, test and deploy the project; links to the standards.",
        ),
        PlanItem(
            path="docs/STANDARDS.md",
            category="docs",
            purpose="The Python standards this project follows, with the enforcing tool for each rule.",
        ),
        PlanItem(
            path=".gitignore",
            category="config",
            purpose="Ignore virtual environments, caches, build output, local env files and Terraform state.",
        ),
        PlanItem(
            path=".env.example",
            category="config",
            purpose="Documented environment variables; secrets left empty.",
        ),
        PlanItem(
            path=".pre-commit-config.yaml",
            category="quality",
            purpose="Local hooks mirroring the CI gates.",
        ),
        PlanItem(
            path=f"src/{pkg}/__init__.py", category="source", purpose="Package marker and version."
        ),
        PlanItem(
            path=f"src/{pkg}/config.py",
            category="source",
            purpose="Typed settings loaded from the environment.",
        ),
        PlanItem(
            path=f"src/{pkg}/logging_config.py",
            category="source",
            purpose="structlog JSON logging with trace correlation.",
        ),
        PlanItem(
            path=f"src/{pkg}/telemetry.py",
            category="source",
            purpose="OpenTelemetry tracer provider and OTLP export.",
        ),
        PlanItem(path="tests/conftest.py", category="tests", purpose="Shared fixtures."),
        PlanItem(
            path="tests/unit/test_config.py", category="tests", purpose="Settings validation tests."
        ),
        PlanItem(
            path="tests/unit/test_logging.py",
            category="tests",
            purpose="Logging and telemetry wiring tests (JSON output, trace ids, exporters).",
        ),
        PlanItem(
            path="scripts/clean_code_check.py",
            category="quality",
            purpose="Complexity, dead code, docstring coverage and forbidden-call gate.",
        ),
        PlanItem(
            path=".github/workflows/ci.yml",
            category="ci",
            purpose="Quality and security gates on every pull request and push.",
        ),
        PlanItem(
            path=".github/workflows/cd.yml",
            category="ci",
            purpose="Build, scan, sign and deploy to dev, test and prod.",
        ),
        PlanItem(
            path=".gitlab-ci.yml",
            category="ci",
            purpose="GitLab mirror of the same stages for the target forge.",
        ),
        PlanItem(
            path="SECURITY.md",
            category="security",
            purpose="Vulnerability reporting and supported versions.",
        ),
        PlanItem(
            path=".gitleaks.toml", category="security", purpose="Secret scanning configuration."
        ),
        PlanItem(
            path="CODEOWNERS", category="config", purpose="Review ownership for the owning team."
        ),
    ]
    if spec.kind is ProjectKind.SERVICE:
        items += [
            PlanItem(
                path=f"src/{pkg}/main.py",
                category="source",
                purpose="FastAPI application factory with health endpoints and middleware.",
            ),
            PlanItem(
                path=f"src/{pkg}/api/routes.py",
                category="source",
                purpose="Versioned API routes with validated request and response models.",
            ),
            PlanItem(
                path=f"src/{pkg}/api/schemas.py",
                category="source",
                purpose="Pydantic request and response schemas.",
            ),
            PlanItem(
                path="tests/unit/test_api.py",
                category="tests",
                purpose="Endpoint tests with the FastAPI test client.",
            ),
            PlanItem(
                path="tests/integration/test_smoke.py",
                category="tests",
                purpose="Smoke tests run against a deployed environment.",
            ),
            PlanItem(
                path="Dockerfile",
                category="container",
                purpose="Multi-stage, non-root, pinned base image, health check.",
            ),
            PlanItem(
                path=".dockerignore",
                category="container",
                purpose="Keep the build context small and free of secrets.",
            ),
            PlanItem(
                path="deploy/helm/Chart.yaml", category="deploy", purpose="Helm chart metadata."
            ),
            PlanItem(
                path="deploy/helm/values.yaml",
                category="deploy",
                purpose="Default values: image, resources, probes, security context, autoscaling.",
            ),
            PlanItem(
                path="deploy/helm/values-dev.yaml",
                category="deploy",
                purpose="Development overrides.",
            ),
            PlanItem(
                path="deploy/helm/values-test.yaml", category="deploy", purpose="Test overrides."
            ),
            PlanItem(
                path="deploy/helm/values-prod.yaml",
                category="deploy",
                purpose="Production overrides with pinned image tag and higher replicas.",
            ),
            PlanItem(
                path="deploy/helm/templates/deployment.yaml",
                category="deploy",
                purpose="Hardened Deployment with probes and workload identity.",
            ),
            PlanItem(
                path="deploy/helm/templates/service.yaml",
                category="deploy",
                purpose="ClusterIP service.",
            ),
            PlanItem(
                path="deploy/helm/templates/ingress.yaml",
                category="deploy",
                purpose="Ingress with TLS.",
            ),
            PlanItem(
                path="deploy/helm/templates/hpa.yaml",
                category="deploy",
                purpose="Horizontal pod autoscaler.",
            ),
            PlanItem(
                path="deploy/helm/templates/pdb.yaml",
                category="deploy",
                purpose="Pod disruption budget.",
            ),
            PlanItem(
                path="deploy/helm/templates/networkpolicy.yaml",
                category="deploy",
                purpose="Default-deny network policy with required egress.",
            ),
            PlanItem(
                path="deploy/helm/templates/serviceaccount.yaml",
                category="deploy",
                purpose="Service account annotated for Azure workload identity.",
            ),
            PlanItem(
                path="deploy/helm/templates/_helpers.tpl",
                category="deploy",
                purpose="Naming and label helpers.",
            ),
            PlanItem(
                path="infra/terraform/main.tf",
                category="infra",
                purpose="Azure resources for the service: resource group, Key Vault, identity, monitoring, AKS namespace binding.",
            ),
            PlanItem(
                path="infra/terraform/variables.tf",
                category="infra",
                purpose="Environment, location and sizing inputs.",
            ),
            PlanItem(
                path="infra/terraform/outputs.tf",
                category="infra",
                purpose="Identity client id, Key Vault name, App Insights connection.",
            ),
            PlanItem(
                path="infra/terraform/providers.tf",
                category="infra",
                purpose="Provider and backend configuration.",
            ),
            PlanItem(
                path="infra/terraform/env/dev.tfvars",
                category="infra",
                purpose="Development sizing.",
            ),
            PlanItem(
                path="infra/terraform/env/test.tfvars", category="infra", purpose="Test sizing."
            ),
            PlanItem(
                path="infra/terraform/env/prod.tfvars",
                category="infra",
                purpose="Production sizing and hardening.",
            ),
        ]
    elif spec.kind is ProjectKind.CLI:
        items += [
            PlanItem(
                path=f"src/{pkg}/cli.py",
                category="source",
                purpose="Argument parsing with validated options and exit codes.",
            ),
            PlanItem(
                path="tests/unit/test_cli.py", category="tests", purpose="CLI behaviour tests."
            ),
            PlanItem(
                path=".github/workflows/release.yml",
                category="ci",
                purpose="Build and publish the wheel on tags.",
            ),
        ]
    elif spec.kind is ProjectKind.WORKER:
        items += [
            PlanItem(
                path=f"src/{pkg}/worker.py",
                category="source",
                purpose="Graceful worker loop with health file and backoff.",
            ),
            PlanItem(
                path="tests/unit/test_worker.py", category="tests", purpose="Worker loop tests."
            ),
            PlanItem(
                path="Dockerfile",
                category="container",
                purpose="Multi-stage, non-root, pinned base image.",
            ),
            PlanItem(
                path="deploy/helm/Chart.yaml", category="deploy", purpose="Helm chart metadata."
            ),
            PlanItem(path="deploy/helm/values.yaml", category="deploy", purpose="Worker defaults."),
            PlanItem(
                path="deploy/helm/templates/deployment.yaml",
                category="deploy",
                purpose="Hardened Deployment without a Service.",
            ),
            PlanItem(
                path="deploy/helm/templates/_helpers.tpl",
                category="deploy",
                purpose="Naming and label helpers.",
            ),
        ]
    else:
        items += [
            PlanItem(
                path=f"src/{pkg}/core.py",
                category="source",
                purpose="Public API of the library with validated inputs.",
            ),
            PlanItem(
                path="tests/unit/test_core.py",
                category="tests",
                purpose="Library tests including property-based tests.",
            ),
            PlanItem(
                path=".github/workflows/release.yml",
                category="ci",
                purpose="Build and publish the wheel on tags.",
            ),
        ]
    return tuple(items)
