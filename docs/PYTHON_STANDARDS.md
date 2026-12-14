# Python standards

These are the standards the delivery onboarding agent applies to itself and to every Python project it generates. The attached client standards file was empty, so this document records the industry defaults adopted on 14 December 2026. Correct it here; the generator reads the same list from `src/onboarding_agent/standards.py`, so keep the two in step.

## Project shape

| Rule | Enforced by |
|---|---|
| `src` layout; package name is the project name with underscores | generator, `pyproject.toml` |
| Python 3.12; `uv` with a committed lock file | `uv sync --locked` in CI |
| Dependencies declared with lower bounds; dev tools in the `dev` dependency group | pip-audit, Dependabot |
| One `README.md`, one `docs/STANDARDS.md`, one `.env.example`; no secrets anywhere in the repository | Gitleaks |

## Code

| Rule | Enforced by |
|---|---|
| Type annotations on every function; `mypy --strict` with the pydantic plugin | mypy |
| Google-style docstrings; coverage at least 90% | interrogate, Ruff `D` |
| Ruff rule set `E F W I N UP B A C4 SIM RET PL PT RUF S D ANN ERA TRY PERF LOG G T20`; line length 100 | Ruff |
| Every input and output across a boundary is a Pydantic model with bounds (`min_length`, `max_length`, `ge`, `le`, `extra="forbid"` on requests) | code review, tests |
| Typed exceptions handled at the boundary; no bare `except`; no silent failure | Ruff `BLE`, `TRY` |
| Cyclomatic complexity at most 10 per function; maintainability index at least 20 per module (radon rank A) | radon via `scripts/clean_code_check.py` |
| No dead code at 80% confidence; no `print` outside the CLI; no debugger calls; no `TODO` without a ticket id | vulture and the clean-code script |
| Structured JSON logs through structlog with `trace_id`, `span_id`, `request_id`, `session_id`; secrets and personal data never logged | logging processors, review |
| OpenTelemetry spans around every external call and state transition; OTLP/HTTP export | `telemetry.py` |

## Tests

| Rule | Enforced by |
|---|---|
| Tests mirror the source tree under `tests/unit`; integration and smoke tests under `tests/integration` with the `smoke` marker | pytest configuration |
| Line and branch coverage at least 85% | `--cov-fail-under=85` |
| Property-based tests for pure logic | Hypothesis |
| Unit tests never touch the network or real credentials | fixtures, offline planner |

## Security

| Rule | Enforced by |
|---|---|
| SAST on every change | Bandit |
| Dependency vulnerabilities fail the build | pip-audit, Trivy |
| Secrets scanning on every change and on history | Gitleaks |
| Container: non-root uid 10001, read-only root filesystem, dropped capabilities, pinned base image, health check | Dockerfile, Hadolint, Trivy image scan, Checkov |
| Signed images with SBOM | cosign, Syft |
| Infrastructure scanned before apply | Checkov, `terraform validate`, `helm lint --strict` |
| Security response headers on every HTTP response; CORS closed by default | middleware |

## Delivery

| Rule | Enforced by |
|---|---|
| Conventional commits; releases are signed tags | CI release workflow |
| Pipeline stages: lint, typecheck, test, clean-code, sast, dependency audit, secrets, container, iac, deploy dev, deploy test, deploy prod | `.github/workflows`, `.gitlab-ci.yml` |
| Deployment only through the pipeline, environment by environment, prod behind a required review | GitHub Environments |
| Infrastructure as code only; one Terraform workspace per environment; remote state | `infra/terraform` |
| Every deployment leaves an audit record: image digest, chart version, actor, environment | job summary, audit ledger |

## Introducing a tool

A tool outside the set above may be added only when a rule cannot be met otherwise. Record the rule, the tool and the reason in this file and in `standards.py` in the same change.
