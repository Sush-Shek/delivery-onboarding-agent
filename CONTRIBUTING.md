# Contributing

Thank you for helping to improve the delivery onboarding agent. This guide explains how to set up,
what every change must pass, and how a change reaches production. The pipeline is described in
detail in [`docs/PIPELINE.md`](docs/PIPELINE.md); the code standards are in
[`docs/PYTHON_STANDARDS.md`](docs/PYTHON_STANDARDS.md).

By contributing you agree that your contribution is licensed under the Apache License 2.0
(section 5 of the licence). Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Set up

Requirements: Python 3.12 and [uv](https://docs.astral.sh/uv/). Docker, Helm and Terraform are only
needed when you touch the image, the chart or the infrastructure.

```bash
git clone <your fork or the repository>
cd delivery-onboarding-agent
uv sync --locked --all-extras --dev       # creates .venv from uv.lock
uv run pre-commit install --install-hooks # runs the quality hooks on every commit
cp .env.example .env                      # never commit .env; AGENT_OFFLINE=true needs no API key
```

## Workflow

1. Open or pick an issue. Work happens in a branch off `main`, for example `feat/ONB-123-short-name`.
2. Make small, focused commits using [Conventional Commits](https://www.conventionalcommits.org/):
   `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`, `ci:`, with a `!` or a
   `BREAKING CHANGE:` footer for incompatible changes.
3. Open a pull request against `main` using the template. Direct pushes to `main` are not possible.
4. Wait for the `CI success` check and a review from a code owner. Squash-merge when both are green.
5. After merge, the CD pipeline deploys to `dev`, then `test`; `prod` waits for a reviewer.

## What every change must pass

Run the same gates locally before you push:

```bash
uv run ruff check . && uv run ruff format --check .   # lint and format
uv run mypy                                           # strict type check
uv run pytest                                         # tests, coverage >= 85%
uv run bandit -c pyproject.toml -r src                # SAST
uv run python scripts/clean_code_check.py             # complexity, dead code, docstrings, hygiene
uv run pre-commit run --all-files                     # everything above plus gitleaks, hadolint, ...
```

The clean-code rules in short: cyclomatic complexity at most 10 per function, maintainability
index at least 65 per module, no dead code, docstring coverage at least 90 percent with a module
docstring in every module, no `print` outside `cli.py` (use the structlog logger), no `breakpoint()`
or `pdb`, and every `TODO` or `FIXME` carries a ticket id such as `ONB-123`.

If you touch the container, chart or infrastructure, also run `hadolint Dockerfile`,
`helm lint deploy/helm/delivery-onboarding-agent --strict -f <each values file>`, and
`terraform fmt -check -recursive && terraform validate` in `infra/terraform`.

There is no supported way to skip a gate. Do not use `--no-verify`, do not add blanket ignores,
and do not lower a threshold to make a change pass. If a rule is wrong for a specific line, add the
narrowest possible suppression with a reason and a ticket id, and expect the reviewer to question it.

## Tests

- Mirror the source tree under `tests/unit`; put integration and smoke tests under
  `tests/integration` (smoke tests carry the `smoke` marker and read `TARGET_URL`).
- Unit tests never use the network or real credentials; the deterministic offline planner exists
  for this reason.
- A bug fix starts with a failing test.

## Secrets and personal data

Never commit credentials, tokens, keys, `.env` files or personal data, not even in tests or
history. Gitleaks runs in pre-commit and in CI over the full history. If you commit a secret by
accident, revoke it first, then tell a maintainer; rewriting history alone is not enough.

## Dependencies

Add runtime dependencies to `[project].dependencies` and tools to the `dev` group in
`pyproject.toml`, then run `uv lock` and commit `uv.lock`. Prefer well-maintained packages with
permissive licences. Dependabot proposes updates weekly; review them like any other change.

## Releases

Maintainers cut a release by creating a signed, annotated tag on a commit of `main`:

```bash
git tag -s v1.2.3 -m "v1.2.3"
git push origin v1.2.3
```

The release workflow re-runs every gate, builds and signs the image, attaches a CycloneDX SBOM and
publishes the GitHub release. Versions follow [Semantic Versioning](https://semver.org/).

## Reporting security problems

Do not use public issues. Follow [SECURITY.md](SECURITY.md).
