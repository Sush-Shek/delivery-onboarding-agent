# CI/CD pipeline

This document explains every stage and gate of the delivery onboarding agent pipeline: what it
checks, why it exists, how to run it locally, and which GitHub settings it relies on. The commands
and image names come from [`docs/CONTRACT.md`](CONTRACT.md); the code rules from
[`docs/PYTHON_STANDARDS.md`](PYTHON_STANDARDS.md).

**Gates cannot be bypassed.** There is no skip flag, no label that disables a check, and no
"emergency" path around branch protection. A failing gate is fixed, not waived (see
[No bypass](#no-bypass)).

## Overview

```
pull request ──► CI (11 gates) ──► CodeQL ──► review (code owner) ──► merge to main
                                                                          │
              ┌───────────────────────────────────────────────────────────┘
              ▼
   CI again on main ──► CD: wait for CI success ► build ► push ► sign ─┐
                                                                       ▼
                  deploy-dev ──► deploy-test ──► [manual approval] ──► deploy-prod
                  (smoke)        (smoke + integration)                 (smoke + verification)

   infra/** changes: infra.yml  fmt + validate + plan per environment on PR; apply is manual
   v* tag on main:   release.yml  CI again ► build ► push :semver ► sign ► SBOM ► GitHub release
```

| Workflow | Trigger | Purpose |
|---|---|---|
| `.github/workflows/ci.yml` | pull request and push to `main`; reusable | all quality gates |
| `.github/workflows/cd.yml` | push to `main`; manual with an environment choice | build, sign, deploy dev, test, prod |
| `.github/workflows/infra.yml` | PR and push touching `infra/**`; manual | Terraform fmt, validate, plan, apply |
| `.github/workflows/codeql.yml` | push, PR, weekly | CodeQL for Python and for the workflows |
| `.github/workflows/release.yml` | tag `v*` | versioned, signed release with SBOM |
| `.github/dependabot.yml` | weekly | updates for uv, Actions, Docker, Terraform |
| `.gitlab-ci.yml` | not run today | mirror of the CI gates for a later move to GitLab |

All workflows follow the same rules: pinned action versions, a minimal `permissions:` block
(`contents: read`, plus `security-events: write` only where SARIF is uploaded, and `id-token:
write` only where Azure OIDC or Sigstore is used), a `timeout-minutes` on every job, concurrency
groups, `set -euo pipefail` in shell steps, and no secrets in files.

## CI gates (`ci.yml`)

Every gate is its own job so that a failure points at one cause. The `CI success` job depends on
all of them and is the single required status check.

| Job | Tool and command | What it checks | Why | Run locally |
|---|---|---|---|---|
| `lint` | `ruff check .`, `ruff format --check .` | Style, imports, bugs, security smells, complexity hints (rule set in `pyproject.toml`), formatting | One enforced style; catches defects before review | `uv run ruff check . && uv run ruff format --check .` |
| `typecheck` | `mypy` (strict, pydantic plugin) | Type correctness of `src/onboarding_agent` | Type errors are the cheapest bugs to catch | `uv run mypy` |
| `test` | `pytest` with coverage | Unit and integration tests, line and branch coverage at least 85 percent. Uploads `coverage.xml` and `junit.xml`, shows JUnit and coverage in the job summary | Behaviour stays correct; coverage cannot erode silently | `uv run pytest --junitxml=junit.xml` |
| `security-sast` | `bandit -c pyproject.toml -r src` | Insecure Python patterns (injection, weak crypto, unsafe deserialisation, ...). JSON report as artifact, SARIF in code scanning | Static application security testing on every change | `uv run bandit -c pyproject.toml -r src` |
| `dependency-audit` | `pip-audit` on the exact set exported from `uv.lock`; Trivy filesystem scan (HIGH and CRITICAL, fixed only) | Known vulnerabilities in third-party packages | Supply-chain risk is the largest practical attack surface | `uv export --locked --all-extras --no-emit-project -o requirements-audit.txt && uv run pip-audit -r requirements-audit.txt --disable-pip --no-deps` |
| `secret-scan` | Gitleaks over the full history, config `.gitleaks.toml` | Committed credentials, keys, tokens | A leaked key stays valid in history even after deletion | `gitleaks detect --config .gitleaks.toml` or the pre-commit hook |
| `clean-code` | `scripts/clean_code_check.py` | Radon complexity at most 10 per function; maintainability index >= 20 per module (radon rank A) | Keeps the code readable and maintainable; the same rules the agent applies to generated projects | `uv run python scripts/clean_code_check.py` (`--json`, `--path DIR` available) |
| `hadolint` | Hadolint with `.hadolint.yaml`; SARIF to code scanning | Dockerfile best practices and shell pitfalls | Small, reproducible, safe images | `hadolint Dockerfile` |
| `container` | `docker/build-push-action` (no push), Trivy image scan (HIGH and CRITICAL, fixed only), container smoke test, CycloneDX SBOM of the image | The image builds; has no known fixable HIGH/CRITICAL vulnerabilities; runs as uid 10001 with a read-only root filesystem and no capabilities; answers `/healthz` and `/readyz` on 8080 | Proves the artefact is deployable and safe before it is published | `docker build -t delivery-onboarding-agent:ci .` then `trivy image delivery-onboarding-agent:ci` |
| `iac` | `terraform fmt -check`, `terraform validate` (no backend), `helm lint --strict` for every `values-*.yaml`, Checkov on Terraform and Helm with `.checkov.yaml` | Formatting and validity of the infrastructure code, chart lint per environment, misconfigurations (public endpoints, missing encryption, privileged pods, ...) | Insecure or broken infrastructure never reaches a plan | `terraform -chdir=infra/terraform fmt -check -recursive`; `helm lint deploy/helm/delivery-onboarding-agent --strict -f deploy/helm/delivery-onboarding-agent/values-dev.yaml`; `checkov -d . --framework terraform helm --config-file .checkov.yaml` |
| `sbom` | `anchore/sbom-action`, CycloneDX JSON of the repository | Inventory of every dependency pinned in `uv.lock` | Lets you answer "are we affected?" within minutes of a new CVE | `syft dir:. -o cyclonedx-json` |
| `ci-success` | aggregate | All of the above succeeded (skipped or cancelled counts as failure) | One stable name for branch protection | n/a |

Notes:

- `uv sync --locked` is used everywhere. A missing or stale `uv.lock` fails the job instead of
  being silently regenerated.
- SARIF uploads (code scanning) are skipped for pull requests from forks and from Dependabot,
  because those get a read-only token. The gates themselves still run and still fail.
- Trivy is pinned by commit SHA because its action publishes no moving major tag and a scanner is
  a high-value supply-chain target. Dependabot keeps the pin current.
- The Trivy gates fail only on fixable HIGH and CRITICAL findings (`ignore-unfixed`); everything
  else they find is still reported in code scanning. `pip-audit` fails on any known vulnerability
  in a pinned package.

## CodeQL (`codeql.yml`)

Runs CodeQL with the `security-extended` query suite on Python and on the workflow files
themselves (script injection, excessive permissions) on every push and pull request to `main`, and
every Monday so that new queries run against unchanged code. Results are in Security, Code
scanning.

## Continuous delivery (`cd.yml`)

| Job | GitHub environment | What it does | Fails when |
|---|---|---|---|
| `verify-ci` | none | Waits (up to 45 minutes) for the `CI success` check of this exact commit | CI failed, was cancelled, or the ref is not `main` |
| `build-and-push` | none (OIDC subject `ref:refs/heads/main`) | Logs in to Azure with OIDC, builds the image once, pushes `<acr>.azurecr.io/delivery-onboarding-agent:<git-sha>` and `:latest-dev` with provenance, signs the digest with cosign (keyless) | Login, build, push or signing fails |
| `deploy-dev` | `dev` | Verifies the cosign signature, `az aks get-credentials` (+ kubelogin), `helm upgrade --install` with `values-dev.yaml`, `--atomic --wait --timeout 10m`; smoke test of `/healthz` and `/readyz`; audit record | Signature invalid, helm upgrade not ready in 10 minutes (automatic rollback), smoke test fails |
| `deploy-test` | `test` | Same as dev with `values-test.yaml`, plus `uv run pytest tests/integration -m smoke` against the deployed service (`TARGET_URL`); moves the `latest-test` tag | As above, or the integration smoke tests fail |
| `deploy-prod` | `prod` (required reviewers) | Waits for approval, then same as dev with `values-prod.yaml`; post-deploy verification: every running container uses the signed digest, and `helm test` calls the endpoints from inside the cluster; moves the `latest-prod` tag | As above, or the verification fails |

Design points:

- **Build once, promote the digest.** Dev, test and prod deploy the same immutable digest. The Helm
  chart receives `image.tag=<git-sha>` and `image.digest=sha256:...` (the digest wins), so a
  re-pushed tag cannot change what runs.
- **Rollback is `helm --atomic`.** If the release does not become ready in 10 minutes Helm rolls
  back to the previous revision and the job fails. A failed `deploy-test` or `deploy-prod` leaves
  the previous version running and blocks the later stages.
- **Signature verification before every rollout.** `cosign verify` requires the keyless identity
  of `cd.yml` on `main`, so an image that was pushed by anything else is refused.
- **Audit record.** Every deploy job, also a failed one, writes a job summary and a single JSON
  line with the environment, status, image digest, chart version, Helm revision, actor, trigger
  and run URL. The line starts with `audit` in the log so it can be searched.
- **Smoke test path.** By default the job uses `kubectl port-forward` to the deployment. Set the
  environment variable `SMOKE_BASE_URL` (for example the ingress URL) to test through the ingress
  instead.
- **Manual runs.** `workflow_dispatch` takes an environment and promotes up to it, always in the
  order dev, test, prod. Choosing `prod` also deploys dev and test first; prod still waits for its
  reviewers.
- **Concurrency.** Deploys are serialised per environment and never cancelled while running. There
  is deliberately no workflow-wide group: a run waiting for the prod approval would otherwise block
  every later dev deploy.
- **Floating tags.** `latest-dev` is moved when an image is built, `latest-test` and `latest-prod`
  only after a successful deploy there. Never deploy from a floating tag; deploys use the digest.

## Infrastructure (`infra.yml`)

| Job | Runs on | What it does |
|---|---|---|
| `validate` | PR, push, manual | `terraform fmt -check -recursive`, `terraform init -backend=false`, `terraform validate` |
| `plan` | PR and push touching `infra/**` (same-repository only) | For each of `dev`, `test`, `prod`: `terraform init` with the remote backend, select the workspace, `terraform plan -detailed-exitcode`. The plan is written to the job summary and posted as one sticky comment per environment on the pull request |
| `apply` | manual, from `main` only | Uses the GitHub environment named like the chosen environment (so prod needs its reviewers), plans, then applies the saved plan when `mode=apply`. Lists the Terraform outputs that `cd.yml` needs |

- Authentication is OIDC: `ARM_USE_OIDC=true`, `ARM_USE_AZUREAD=true` (state access with Entra ID,
  no storage keys), `ARM_CLIENT_ID`, `ARM_TENANT_ID`, `ARM_SUBSCRIPTION_ID` from the same secrets
  as CD.
- The backend is configured at init time from the variables `TF_STATE_RG`, `TF_STATE_SA` and
  `TF_STATE_CONTAINER` (and optionally `TF_STATE_KEY`, default `delivery-onboarding-agent.tfstate`).
- One Terraform workspace per environment. `main.tf` refuses to run when the workspace and
  `environment` differ, so the wrong tfvars file cannot touch another environment's state.
- `-var-file=env/<environment>.tfvars` selects the sizing; `github_repository` is set from the
  running repository. `DEPLOY_PRINCIPAL_OBJECT_ID` (printed by the bootstrap script) becomes
  `deploy_principal_object_ids`, which grants the CD identity AcrPush and the AKS roles.
- The plan file never leaves the runner. It can contain secret values and artefacts of a public
  repository are readable by anyone.
- Apply is manual on purpose. Infrastructure changes are reviewed in the pull request (plan
  comments), merged, and then applied environment by environment.

## Release (`release.yml`)

Push a signed, annotated tag `vMAJOR.MINOR.PATCH[-prerelease]` on a commit of `main`:

1. The workflow re-runs the whole CI (`ci.yml` is reusable) on the tagged commit.
2. It verifies the tag name, that the tag is annotated and signature-verified by GitHub, and that
   the commit is reachable from `main`.
3. It builds the image and pushes `<acr>.azurecr.io/delivery-onboarding-agent:<semver>`. It does
   not touch the `<git-sha>` tag, which belongs to CD.
4. It signs the digest with cosign (keyless), generates a CycloneDX SBOM of that digest, and
   creates the GitHub release with generated notes and the SBOM attached. Tags with a hyphen are
   marked as pre-releases.

The release job uses the GitHub environment `release`, because Azure federated credentials cannot
match a tag pattern; the environment is the stable OIDC subject. Restrict its deployment tags to
`v*`.

## Local quality gates (pre-commit)

```bash
uv run pre-commit install --install-hooks
uv run pre-commit run --all-files
```

| Hook | Mirrors CI job |
|---|---|
| `ruff check`, `ruff format` | `lint` |
| `mypy` | `typecheck` |
| `bandit` | `security-sast` |
| `gitleaks` | `secret-scan` |
| `clean-code` | `clean-code` |
| `hadolint-docker` | `hadolint` |
| `terraform_fmt`, `helm-lint` | `iac` |
| `check-yaml`, `check-toml`, `end-of-file-fixer`, `trailing-whitespace`, `detect-private-key`, `check-added-large-files` | hygiene |

Python hooks run through `uv run`, so they use the versions locked in `uv.lock`, exactly like CI.
Tests, the dependency audit, the container build, Checkov and the SBOM run only in CI.

## No bypass

The pipeline is only trustworthy if nothing can skip it.

- Do not use `git commit --no-verify`: CI repeats every check, so it only delays the failure.
- Do not disable, delete or weaken a workflow, a threshold or a scanner configuration to get a
  change through. Changes to `.github/`, `scripts/`, `.gitleaks.toml`, `.hadolint.yaml`,
  `.checkov.yaml` and `Dockerfile` are owned by code owners and reviewed like production code.
- Suppress a single finding only at the finding, with a reason and a ticket id
  (`# noqa: S603 - reason`, `# hadolint ignore=DL3008`, `#checkov:skip=CKV_...`, a
  `checkov.io/skipN` annotation). There are no global skip lists.
- Administrators are bound by the same branch protection ("Do not allow bypassing the above
  settings").
- A production incident is handled by rolling forward through the pipeline, or by `helm rollback`
  to a previous, already verified revision. It is not handled by deploying from a laptop.

## Required GitHub settings

The workflows assume these settings. Configure them once after creating the repository.

### Branch protection (a ruleset for `main`)

- Require a pull request before merging; at least 1 approval; dismiss stale approvals; require
  review from Code Owners (replace `OWNER` in `.github/CODEOWNERS` first); require approval of the
  most recent push when there is more than one contributor.
- Require status checks to pass and require branches to be up to date: **`CI success`**, plus the
  CodeQL checks (`Analyze (python)`, `Analyze (actions)`). Do not require checks of workflows that
  only run for some paths (such as `infra.yml`): a required check that never reports blocks every
  pull request that does not trigger it. Infrastructure pull requests are covered because the
  `iac` job of CI always runs `terraform fmt` and `validate`.
- Require linear history (squash or rebase merge); require signed commits if every contributor
  has a signing key.
- Block force pushes and deletions; do not allow bypassing the rules, also for administrators.
- A tag ruleset for `v*`: only maintainers may create them; block deletion and updates.

### Environments (Settings, Environments)

| Environment | Required reviewers | Deployment branches or tags | Used by |
|---|---|---|---|
| `dev` | none | `main` | `deploy-dev`, `infra.yml` apply |
| `test` | optional | `main` | `deploy-test`, `infra.yml` apply |
| `prod` | **yes** (at least one person other than the author; enable "Prevent self-review") and an optional wait timer | `main` | `deploy-prod`, `infra.yml` apply |
| `release` | optional | tags `v*` | `release.yml` |

### Secrets (repository level; an environment secret of the same name overrides it)

| Secret | Value | Source |
|---|---|---|
| `AZURE_CLIENT_ID` | Application (client) id of the app registration | `scripts/bootstrap_azure_oidc.sh` |
| `AZURE_TENANT_ID` | Entra tenant id | same |
| `AZURE_SUBSCRIPTION_ID` | Azure subscription id | same |

These are identifiers, not credentials: OIDC federation has no client secret. They are stored as
secrets so that they are masked in logs.

### Variables

| Variable | Scope | Value | Used by |
|---|---|---|---|
| `ACR_NAME` | repository | Registry name without `.azurecr.io` | cd, release |
| `TF_STATE_RG`, `TF_STATE_SA`, `TF_STATE_CONTAINER` | repository | Terraform state location | infra |
| `TF_STATE_KEY` | repository, optional | State blob name, default `delivery-onboarding-agent.tfstate` | infra |
| `DEPLOY_PRINCIPAL_OBJECT_ID` | repository | Object id of the CD service principal | infra |
| `AKS_RESOURCE_GROUP` | each environment | Terraform output `resource_group_name` | cd |
| `AKS_CLUSTER_NAME` | each environment | Terraform output `aks_name` | cd |
| `KEY_VAULT_NAME` | each environment | Terraform output `key_vault_name` | cd (Helm `azure.keyVaultName`) |
| `WORKLOAD_IDENTITY_CLIENT_ID` | each environment | Terraform output `workload_identity_client_id` | cd (Helm `workloadIdentity.clientId`) |
| `INGRESS_HOST` | each environment | Terraform output `ingress_fqdn` or your DNS name | cd (Helm `ingress.host`) |
| `K8S_NAMESPACE` | environment, optional | Release namespace, default `onboarding` | cd |
| `SMOKE_BASE_URL` | environment, optional | Base URL for smoke tests instead of port-forward | cd |

`scripts/bootstrap_azure_oidc.sh` creates the Azure side (app registration, role assignments,
federated credentials for `environment:dev|test|prod|release`, `ref:refs/heads/main` and
`pull_request`, and the Terraform state storage) and prints the exact `gh secret set` and
`gh variable set` commands. The job summary of an infrastructure apply lists the per-environment
variables.

### Repository security features (Settings, Code security)

Enable: Dependabot alerts and security updates, secret scanning with push protection, code
scanning (the CodeQL and SARIF uploads need it), and private vulnerability reporting. Under
Settings, Actions, General: set "Workflow permissions" to read-only, and allow only GitHub-owned
and the specific third-party actions that the workflows use.

### Operational notes

- **Public repository.** Workflow logs and job summaries of a public repository are readable by
  everyone. Terraform plans list resource names and attributes (sensitive values are redacted by
  Terraform). If that is not acceptable, keep infrastructure runs in a private repository.
- **Pull request access to Azure.** The `pull_request` federated credential lets workflows of
  branches in this repository authenticate (fork pull requests cannot). That identity holds
  Contributor, so treat write access to the repository as write access to Azure, and prefer a
  separate read-only identity for plans in a stricter setup (`--no-pull-request-credential`
  switches the credential off).
- **API server access.** The workflows reach the AKS API server from GitHub-hosted runners, whose
  addresses change. With `aks_authorized_ip_ranges` or a private cluster, use a self-hosted runner
  inside the network or an approved address range.
- **Helm version.** The workflows use Helm 3 and `--atomic`. On Helm 4 replace `--atomic` with
  `--rollback-on-failure`.
- **Provider lock file.** `.terraform.lock.hcl` is git-ignored; HashiCorp recommends committing
  it so that provider versions are reproducible and Dependabot can update them.

## GitLab mirror (`.gitlab-ci.yml`)

The repository will move to GitLab later. `.gitlab-ci.yml` mirrors the CI gates so that the move
needs no redesign. It is not run today and covers only CI.

| GitHub job | GitLab job(s) | Notes |
|---|---|---|
| `lint` | `lint` | |
| `typecheck` | `typecheck` | |
| `test` | `test` | JUnit and Cobertura reports are wired to GitLab's test and coverage views |
| `security-sast` | `security-sast` | Reports are kept as artefacts; GitLab's native SAST report format differs |
| `dependency-audit` | `dependency-audit`, `trivy-fs` | |
| `secret-scan` | `secret-scan` | Gitleaks image, full history (`GIT_DEPTH: 0`) |
| `clean-code` | `clean-code` | |
| `hadolint` | `hadolint` | |
| `container` | `container-build`, `container-scan`, `sbom-image` | Docker-in-Docker needs a privileged runner; the image travels between jobs as a tar artefact |
| `iac` | `terraform-validate`, `helm-lint`, `checkov` | |
| `sbom` | `sbom` | |
| `ci-success` | none | A GitLab pipeline is green only when every job is |

What changes on GitLab:

- Branch protection becomes protected branches plus "Pipelines must succeed" and merge request
  approvals with Code Owners; the CODEOWNERS file moves to `.gitlab/CODEOWNERS` or the repository
  root, with GitLab syntax for sections.
- GitHub Environments become GitLab Environments with protected environments (prod approvals).
- Azure OIDC uses GitLab ID tokens (`id_tokens:` with audience `api://AzureADTokenExchange`) and
  federated credentials whose issuer is the GitLab instance and whose subject is
  `project_path:<group>/<project>:ref_type:branch:ref:main` (or an environment-scoped subject).
  `scripts/bootstrap_azure_oidc.sh` creates GitHub subjects; add the GitLab subjects in the same way.
- cosign keyless signing works with GitLab ID tokens (`SIGSTORE_ID_TOKEN`); the verification
  identity then changes from the GitHub workflow path to the GitLab project and ref.
- CodeQL, Dependabot and the GitHub release step have GitLab counterparts (GitLab SAST, Renovate,
  `release:` keyword); they are not mirrored yet.
- Keep the tool versions in the `variables:` block of `.gitlab-ci.yml` equal to the ones in the
  GitHub workflows.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `uv sync --locked` fails: lockfile needs to be updated | `pyproject.toml` changed without `uv lock`; run `uv lock` and commit `uv.lock` |
| `clean-code` reports a missing module docstring in an `__init__.py` | Every module under `src/onboarding_agent` needs a docstring, also empty `__init__.py` files |
| `secret-scan` finds a placeholder | Rewrite it so it is obviously fake, or add a narrow regex with a reason to `.gitleaks.toml`; never allowlist a real secret |
| `deploy-*` fails with "signature" error | The image was not signed by `cd.yml` on `main`; rebuild through CD |
| `deploy-*` fails at `kubectl`/`helm` with a timeout | The API server restricts source addresses; see "API server access" above |
| `deploy-test` fails with "no tests ran" | `tests/integration` needs tests marked `smoke` that read `TARGET_URL` |
| `infra.yml` plan fails at init | Repository variables `TF_STATE_*` missing, or the identity lacks Storage Blob Data Contributor on the state account |
