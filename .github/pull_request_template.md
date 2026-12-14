## What and why

<!-- What does this change do, and why is it needed? Link the ticket, for example ONB-123. -->

## How it was tested

<!-- Commands you ran, environments you tried, screenshots or logs where useful. -->

## Checklist

- [ ] The PR title follows Conventional Commits (`feat:`, `fix:`, `chore:` ...) and the ticket id is in the title or body.
- [ ] `uv run ruff check . && uv run ruff format --check .` pass.
- [ ] `uv run mypy` passes (strict).
- [ ] `uv run pytest` passes with coverage at or above 85 percent; new behaviour has tests.
- [ ] `uv run python scripts/clean_code_check.py` passes (complexity, dead code, docstrings, no `print`, no ticketless `TODO`).
- [ ] No secrets, keys, tokens or personal data are added (pre-commit runs gitleaks).
- [ ] Dependencies changed? `uv.lock` is committed and `uv run pip-audit` is clean.
- [ ] Docs updated (`README.md`, `docs/`) where behaviour, configuration or operations changed.

### If this touches the container, Helm chart or Terraform

- [ ] `hadolint Dockerfile`, `helm lint` for every `values-*.yaml`, and `terraform fmt -check` / `terraform validate` pass.
- [ ] Checkov findings are fixed, or each skip is justified in the code with a ticket id.
- [ ] Rollout and rollback were considered (Helm `--atomic`, Terraform plan reviewed in the PR comment).
- [ ] No new permission, network path or public endpoint is added without a reason stated above.

### Breaking changes

<!-- Configuration, API or contract changes that need action from operators or consumers. Write "none" if there are none. -->
