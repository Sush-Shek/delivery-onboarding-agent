# Security policy

## Reporting a vulnerability

Please report suspected vulnerabilities privately. Do not open a public issue, pull request or
discussion for a security problem.

Use GitHub private vulnerability reporting: open the **Security** tab of this repository, choose
**Report a vulnerability**, and describe the problem. If that option is not visible, open a public
issue that says only "security contact requested" (no details) and a maintainer will arrange a
private channel.

Useful details: the affected component (service, container image, Helm chart, Terraform, pipeline),
the version or commit, steps to reproduce, the impact you expect, and any suggested fix.

Never include real credentials, tokens or personal data in a report. If you found a secret in the
repository or its history, say where it is, but do not paste it.

## What to expect

| Step | Target |
|---|---|
| Acknowledgement of your report | within 3 working days |
| First assessment (accepted, needs information, or not a vulnerability) | within 7 days |
| Fix or mitigation for a confirmed critical or high issue | within 30 days |
| Fix or mitigation for a confirmed medium or low issue | within 90 days |

These are targets for a small project, not a contractual commitment. We will keep you informed,
agree a disclosure date with you, and credit you in the advisory unless you prefer otherwise.

## Supported versions

Only the latest release and the `main` branch receive security fixes. Please reproduce a problem on
one of them before reporting.

## Scope

In scope: the code in this repository, the published container image, the Helm chart, the
Terraform modules, and the CI/CD workflows (for example script injection, excessive token
permissions, or a way to deploy an unsigned image).

Out of scope: findings that need physical access or a compromised maintainer account, denial of
service by sheer volume, social engineering, and vulnerabilities in third-party services or
dependencies that are not reachable through this project (report those upstream).

## How the project defends itself

- Every change passes static analysis (Ruff, mypy, Bandit, CodeQL), secret scanning (Gitleaks),
  dependency audit (pip-audit, Trivy), Dockerfile lint (Hadolint), infrastructure scanning
  (Checkov) and a clean-code gate before it can merge. See `docs/PIPELINE.md`.
- Dependencies are pinned in `uv.lock` and updated weekly by Dependabot.
- Images are built once, signed with Sigstore cosign (keyless) and verified again before every
  deployment. Each release carries a CycloneDX SBOM.
- Azure access from GitHub Actions uses OIDC federation; no long-lived cloud credential is stored.
- The container runs as a non-root user with a read-only root filesystem and dropped capabilities.

Verify a published image yourself:

```bash
cosign verify <registry>/delivery-onboarding-agent@<digest> \
  --certificate-identity-regexp '^https://github\.com/<owner>/<repo>/\.github/workflows/(cd|release)\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

## Safe harbour

Good-faith research that follows this policy, avoids privacy violations and service disruption,
and gives us reasonable time to respond will not be pursued by the maintainers.
