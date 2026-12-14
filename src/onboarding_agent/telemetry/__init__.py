"""OpenTelemetry wiring."""

from onboarding_agent.telemetry.otel import configure_telemetry, get_tracer

__all__ = ["configure_telemetry", "get_tracer"]
