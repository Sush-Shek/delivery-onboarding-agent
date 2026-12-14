# syntax=docker/dockerfile:1.7
#
# Delivery onboarding agent - production image.
#
# Design choices
#   * Multi-stage: the builder holds uv and the build toolchain, the runtime stage only holds
#     the Python interpreter plus a ready-made virtualenv.
#   * python:3.12-slim (not distroless): uvicorn[standard] ships native wheels (uvloop,
#     httptools) that need the glibc/libstdc++ layout of the official image; slim keeps the
#     image small and avoids apt entirely (no unpinned packages, hadolint DL3008 clean).
#   * Non-root (uid 10001), no shell login, no home directory, root filesystem can be mounted
#     read-only: the only writable path is /tmp (an emptyDir in Kubernetes).
#   * No secrets are baked in. Configuration and secrets arrive as environment variables.
#   * Base images are pinned by tag; pin by digest through Dependabot/Renovate (docker
#     ecosystem) rather than by hand so that security patches keep flowing.

ARG PYTHON_VERSION=3.12.12
ARG DEBIAN_RELEASE=bookworm
# uv is copied from its official image. Bump the tag with Dependabot/Renovate (docker ecosystem).
ARG UV_VERSION=0.13.6

# ---------------------------------------------------------------------------------------------
# uv binary stage (pinned) - referenced by "COPY --from=uv" so that hadolint can resolve it.
# ---------------------------------------------------------------------------------------------
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# ---------------------------------------------------------------------------------------------
# Builder: resolves and installs dependencies from uv.lock into /app/.venv, then installs the
# project itself (non-editable) so that the runtime image does not need the source tree.
# ---------------------------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-${DEBIAN_RELEASE} AS builder

COPY --from=uv /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Build with --build-arg INSTALL_REDIS=true to include the optional "redis" extra
# (required when CACHE_BACKEND=redis).
ARG INSTALL_REDIS=false

# Layer 1: third-party dependencies only. This layer is cached until pyproject.toml or uv.lock
# change. README.md is needed later because pyproject.toml declares it as the package readme.
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "${INSTALL_REDIS}" = "true" ]; then \
      uv sync --locked --no-dev --no-install-project --extra redis; \
    else \
      uv sync --locked --no-dev --no-install-project; \
    fi

# Layer 2: the project itself, built as a regular (non-editable) wheel into the same venv.
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "${INSTALL_REDIS}" = "true" ]; then \
      uv sync --locked --no-dev --no-editable --extra redis; \
    else \
      uv sync --locked --no-dev --no-editable; \
    fi

# ---------------------------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-${DEBIAN_RELEASE} AS runtime

ARG VERSION=0.1.0
ARG REVISION=unknown
ARG BUILD_DATE=unknown
ARG SOURCE_URL=https://github.com/OWNER/delivery-onboarding-agent

# OCI image annotations (https://github.com/opencontainers/image-spec/blob/main/annotations.md).
# CI passes REVISION=$GITHUB_SHA, SOURCE_URL=$GITHUB_SERVER_URL/$GITHUB_REPOSITORY.
LABEL org.opencontainers.image.title="delivery-onboarding-agent" \
      org.opencontainers.image.description="Intent-driven onboarding agent that plans and generates standards-compliant Python repositories" \
      org.opencontainers.image.source="${SOURCE_URL}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.licenses="Apache-2.0"

# PYTHONDONTWRITEBYTECODE: bytecode was precompiled by uv in the builder; never write at runtime
# (read-only root filesystem). HOME, TMPDIR and the app's writable paths (generated projects,
# audit ledger) point at /tmp, the only writable location.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=random \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH="/app/.venv/bin:${PATH}" \
    HOME=/tmp \
    TMPDIR=/tmp \
    PORT=8080 \
    WORKSPACE_ROOT=/tmp/workspace \
    AUDIT_LOG_PATH=/tmp/audit.jsonl

# Apply pending Debian security updates so the image does not carry fixed HIGH CVEs between base
# image rebuilds (Trivy gates on fixed CRITICAL/HIGH). No packages are installed, only upgraded.
# hadolint ignore=DL3005
RUN apt-get update \
    && apt-get -y upgrade --no-install-recommends \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Fixed uid/gid so that Kubernetes runAsUser/fsGroup (10001) match the image. System account with
# no home directory and no login shell.
RUN groupadd --system --gid 10001 app \
    && useradd --system --no-log-init --uid 10001 --gid 10001 \
       --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin app

WORKDIR /app

# Virtualenv is owned by root and read-only for the app user: the code cannot modify itself.
COPY --from=builder /app/.venv /app/.venv

USER 10001:10001

EXPOSE 8080

# Used by plain docker / compose. Kubernetes ignores HEALTHCHECK and uses the probes in the chart.
# python is used instead of curl because the slim image does not ship curl.
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status == 200 else 1)"]

CMD ["uvicorn", "onboarding_agent.main:app", "--host", "0.0.0.0", "--port", "8080"]
