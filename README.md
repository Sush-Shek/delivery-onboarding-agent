# Delivery onboarding agent

An intent-driven agent that onboards new software projects. A user says what they want in plain language; the agent asks only for what it cannot infer, proposes a concrete plan, waits for the user to accept, revise or reject it, and only then generates a standards-compliant Python project with quality gates, security scanning, a hardened container, a Helm chart, Terraform for Azure and a GitHub Actions pipeline. Every step is recorded in a hash-chained audit ledger.

This iteration implements **Python** projects (service, CLI, worker, library). Java, Node and TypeScript are recognised and declined with a clear message; they are planned for later iterations.

## How it works

```
intent ──> clarify (options) ──> propose plan ──> human decision ──> generate ──> download / publish
                                     ^                 │ revise (max 5)
                                     └─────────────────┘
```

| Component | Responsibility |
|---|---|
| `agent/intent.py` | Rule-based inference of language, kind, data class, name and features from the prompt; clarifying questions with options for the rest |
| `agent/planner.py` | `ClaudePlanner` asks Claude (`claude-opus-5-5`, structured output, prompt caching) for the plan summary, per-file purposes and risks; `OfflinePlanner` builds the same plan deterministically. The model never writes code |
| `harness/runner.py` | State machine, human gate, revision and input budgets, audit of every transition |
| `generators/` | Jinja templates rendering the accepted plan into files; output confined to the workspace, archived and hashed |
| `audit/ledger.py` | Append-only JSONL ledger with a SHA-256 hash chain and `verify()` |
| `api/` | FastAPI routes under `/api/v1`; every request and response is a bounded Pydantic schema |
| `ui/` | Single page, no framework, no external requests |
| `publish/github.py` | Creates a private repository and pushes the generated project (optional) |
| `telemetry/`, `logging_config.py` | OpenTelemetry spans with OTLP export; structlog JSON logs with trace, request and session ids |
| `cache.py` | TTL cache for plans (memory or Redis) so identical intents do not pay for a second model call |

## Run locally

```bash
uv sync --all-extras --dev
cp .env.example .env            # optional; without ANTHROPIC_API_KEY the offline planner is used
uv run python -m onboarding_agent
# open http://localhost:8080
```

Or from the terminal:

```bash
uv run onboarding-agent "Onboard a Python service called payments-ledger for confidential data on Azure"
```

Sign in for live planning with `ant auth login` or set `ANTHROPIC_API_KEY`. In the cluster the key comes from Key Vault.

## Quality and security gates

Run everything the pipeline runs:

```bash
uv run pre-commit run --all-files
uv run pytest                          # coverage gate 85%
uv run python scripts/clean_code_check.py
```

The full pipeline (lint, types, tests, clean code, SAST, dependency audit, secrets, container scan, SBOM, signing, IaC scan, deploy dev → test → prod) is described in [docs/PIPELINE.md](docs/PIPELINE.md). The standards applied to this repository and to every generated project are in [docs/PYTHON_STANDARDS.md](docs/PYTHON_STANDARDS.md).

## Deploy to Azure

Terraform in `infra/terraform` creates the resource group, AKS, ACR, Key Vault, Log Analytics and Application Insights per environment; the Helm chart in `deploy/helm/delivery-onboarding-agent` deploys the service with workload identity, Key Vault-backed secrets, autoscaling, disruption budget and network policy. GitHub Actions deploys from `main` through `dev`, `test` and `prod` environments using OIDC, with a required review before `prod`. Step by step: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). One-time Azure and GitHub wiring: `scripts/bootstrap_azure_oidc.sh`.

## Configuration

See [.env.example](.env.example). All settings are validated at start-up (`config.py`); secrets are never logged.

## Repository layout

```
src/onboarding_agent/   application (see table above)
tests/                  unit tests (hermetic) and smoke tests (marker `smoke`, need TARGET_URL)
scripts/                clean_code_check.py, bootstrap_azure_oidc.sh
deploy/helm/            Helm chart and per-environment values
infra/terraform/        Azure infrastructure, modules, per-environment tfvars
.github/workflows/      ci, cd, infra, codeql, release
.gitlab-ci.yml          GitLab mirror of the CI stages for the target forge
docs/                   standards, pipeline, deployment, build contract
```

## Licence

Apache-2.0.
