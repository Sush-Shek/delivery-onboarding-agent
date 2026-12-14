"""FastAPI application factory.

Wires settings, logging, telemetry, the audit ledger, the cache, the planner,
the generator, the optional publisher and the harness, then mounts the API and
the UI. ``uvicorn onboarding_agent.main:app`` is the production entry point.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from onboarding_agent import __version__
from onboarding_agent.agent.planner import build_planner
from onboarding_agent.api.routes import router
from onboarding_agent.api.schemas import HealthResponse
from onboarding_agent.audit import AuditLedger
from onboarding_agent.cache import build_cache
from onboarding_agent.config import Settings, get_settings
from onboarding_agent.generators import CookiecutterGenerator
from onboarding_agent.harness import Harness, SessionStore
from onboarding_agent.logging_config import configure_logging, get_logger
from onboarding_agent.publish import GitHubPublisher
from onboarding_agent.telemetry import configure_telemetry
from onboarding_agent.templates_registry import TemplateFetcher, TemplateRegistry
from onboarding_agent.ui.views import ui_router

_log = get_logger(__name__)
_STATIC = Path(__file__).parent / "ui" / "static"


def build_harness(settings: Settings) -> tuple[Harness, bool]:
    """Assemble the harness and report whether publishing is configured."""
    ledger = AuditLedger(settings.audit_log_path)
    cache = build_cache(
        settings.cache_backend,
        max_entries=settings.cache_max_entries,
        ttl_seconds=settings.cache_ttl_seconds,
        redis_url=settings.redis_url.get_secret_value() if settings.redis_url else None,
    )
    publisher = None
    if settings.github_token and settings.github_owner:
        publisher = GitHubPublisher(
            settings.github_token.get_secret_value(),
            settings.github_owner,
            private=settings.github_repo_private,
        )
    registry = TemplateRegistry(settings.template_python_repo, settings.template_python_ref)
    fetcher = TemplateFetcher(
        settings.template_cache_dir,
        token=settings.github_token.get_secret_value() if settings.github_token else None,
    )
    generator = CookiecutterGenerator(settings.workspace_root, registry, fetcher)
    harness = Harness(
        store=SessionStore(settings.session_ttl_seconds),
        planner=build_planner(settings, cache, generator.catalogue, generator.template_label),
        generator=generator,
        ledger=ledger,
        publisher=publisher,
        max_prompt_chars=settings.max_prompt_chars,
        auto_publish=settings.auto_publish,
    )
    return harness, publisher is not None


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    _log.info("startup", version=__version__, **settings.safe_dict())
    yield
    _log.info("shutdown")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. ``settings`` can be injected for tests."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.app_env != "dev")
    app = FastAPI(
        title="Delivery onboarding agent",
        version=__version__,
        lifespan=_lifespan,
        docs_url="/docs" if not settings.is_prod else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.harness, app.state.publish_available = build_harness(settings)
    app.state.planner_mode = "claude" if settings.live_planning_enabled else "offline"

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        response = await call_next(request)
        response.headers["x-request-id"] = request_id
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["x-frame-options"] = "DENY"
        response.headers["referrer-policy"] = "no-referrer"
        response.headers["content-security-policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "detail": "invalid request",
                "errors": [str(e.get("msg")) for e in exc.errors()][:10],
            },
        )

    @app.get("/healthz", response_model=HealthResponse, include_in_schema=False)
    async def healthz() -> HealthResponse:
        return HealthResponse(status="ok", version=__version__, planner=app.state.planner_mode)

    @app.get("/readyz", response_model=HealthResponse, include_in_schema=False)
    async def readyz() -> HealthResponse:
        return HealthResponse(status="ready", version=__version__, planner=app.state.planner_mode)

    app.include_router(router)
    app.include_router(ui_router)
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")
    configure_telemetry(settings, app)
    return app


app = create_app()
