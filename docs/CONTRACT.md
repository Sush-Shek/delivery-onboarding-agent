# Build contract (shared by application, CI/CD and infrastructure)

| Item | Value |
|---|---|
| Package | `onboarding_agent` under `src/`, Python 3.12, managed with `uv` (lock file committed) |
| Entry point | `uvicorn onboarding_agent.main:app --host 0.0.0.0 --port 8080` |
| Container | `Dockerfile` at repo root, multi-stage, non-root user `app` (uid 10001), listens on 8080 |
| Health | `GET /healthz` (liveness), `GET /readyz` (readiness), `GET /metrics` not exposed; OTel OTLP/HTTP export |
| Image | `<acr>.azurecr.io/delivery-onboarding-agent:<git-sha>` and `:<semver>` on tags |
| Environments | `dev`, `test`, `prod`; GitHub Environments with the same names hold Azure OIDC secrets |
| Azure | one resource group per environment, ACR (shared, in `shared` RG), AKS, Key Vault, Log Analytics, Application Insights, user-assigned identity with workload identity federation for the app |
| Secrets in cluster | synced from Key Vault with the Secrets Store CSI driver; env vars `ANTHROPIC_API_KEY`, `GITHUB_TOKEN` |
| Helm | chart `deploy/helm/delivery-onboarding-agent`, values per environment `values-dev.yaml`, `values-test.yaml`, `values-prod.yaml` |
| Terraform | `infra/terraform`, remote state in Azure Storage, one workspace per environment |
| Quality gates (CI) | `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run pytest` (coverage >= 85%), `uv run bandit -c pyproject.toml -r src`, `uv run pip-audit`, `uv run python scripts/clean_code_check.py`, Gitleaks, Trivy (fs + image), Checkov (Terraform + Helm), Hadolint, Helm lint, SBOM (Syft/CycloneDX) |
| Templates | Generated projects come from `https://github.com/Sush-Shek/cookiecutter-python` (`service/`, `cli/`, `worker/`, `library/`) at `TEMPLATE_PYTHON_REF`; the agent's `templates` CI job bakes every kind at that ref |
| Clean-code script | `scripts/clean_code_check.py`: radon cyclomatic complexity <= B per function, maintainability index >= 20 per module (radon rank A), vulture dead code at 80% confidence, interrogate docstring coverage >= 90%, no `print`, no `TODO` without a ticket id |
| Bootstrap for GitHub -> Azure | `scripts/bootstrap_azure_oidc.sh` creates the app registration, federated credentials per environment and prints the GitHub secrets to set |
| Logging | structlog JSON to stdout; fields `event`, `level`, `timestamp`, `trace_id`, `span_id`, `request_id`, `session_id` |
| Audit | append-only JSONL audit events (`audit.jsonl` locally, stdout stream `audit` in cluster) with hash chain |
