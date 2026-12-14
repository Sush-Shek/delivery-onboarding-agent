"""Tracer provider set-up and FastAPI instrumentation.

With ``OTEL_EXPORTER_OTLP_ENDPOINT`` set, spans go to that collector over
OTLP/HTTP. In ``dev`` without an endpoint they are printed to the console; in
``test`` and ``prod`` without an endpoint nothing is exported, but spans are
still created so log correlation keeps working.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_VERSION, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from onboarding_agent import __version__

if TYPE_CHECKING:
    from fastapi import FastAPI

    from onboarding_agent.config import Settings

_configured = False


def configure_telemetry(settings: Settings, app: FastAPI | None = None) -> TracerProvider:
    """Install the global tracer provider and instrument ``app`` if given.

    Args:
        settings: Runtime settings deciding the exporter.
        app: Optional FastAPI application to instrument.

    Returns:
        The tracer provider in use.
    """
    global _configured  # noqa: PLW0603 - module-level guard against double set-up
    resource = Resource.create(
        {
            SERVICE_NAME: settings.otel_service_name,
            SERVICE_VERSION: __version__,
            "deployment.environment": settings.app_env,
        }
    )
    provider = TracerProvider(resource=resource)
    if settings.otel_exporter_otlp_endpoint:
        endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/") + "/v1/traces"
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    elif settings.app_env == "dev":
        provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    if not _configured:
        trace.set_tracer_provider(provider)
        _configured = True
    if app is not None:
        from opentelemetry.instrumentation.fastapi import (  # noqa: PLC0415 - optional
            FastAPIInstrumentor,
        )

        FastAPIInstrumentor.instrument_app(
            app, tracer_provider=provider, excluded_urls="healthz,readyz,static"
        )
    return provider


def get_tracer(name: str) -> trace.Tracer:
    """Return a tracer scoped to ``name``."""
    return trace.get_tracer(name, __version__)
