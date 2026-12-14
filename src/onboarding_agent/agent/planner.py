"""Plan generation: the agent proposes, the human disposes.

Two planners implement the same protocol. :class:`ClaudePlanner` asks Claude
for a structured plan (validated against :class:`~onboarding_agent.models.Plan`
through the SDK's ``messages.parse``). :class:`OfflinePlanner` builds the same
plan deterministically from templates, used in tests, demos and whenever no
API key is configured. Both produce only a proposal; nothing is written until
the human accepts it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

import anthropic
from anthropic.types import TextBlockParam
from pydantic import BaseModel, Field, ValidationError

from onboarding_agent.cache import Cache, cache_key
from onboarding_agent.config import Settings
from onboarding_agent.logging_config import get_logger
from onboarding_agent.models import Plan, PlanItem, ProjectKind, ProjectSpec
from onboarding_agent.standards import PIPELINE_STAGES, STANDARDS, TOOLS
from onboarding_agent.telemetry import get_tracer

_log = get_logger(__name__)
_tracer = get_tracer(__name__)
Catalogue = Callable[[ProjectSpec], tuple[PlanItem, ...]]


class PlannerError(RuntimeError):
    """Raised when no plan could be produced."""


class Planner(Protocol):
    """Produces a :class:`Plan` for a resolved :class:`ProjectSpec`."""

    def propose(self, spec: ProjectSpec, feedback: str = "") -> Plan:
        """Return a plan; ``feedback`` carries the user's revision comments."""
        ...


class OfflinePlanner:
    """Deterministic planner: the template's file list plus the standards catalogue."""

    def __init__(
        self, catalogue: Catalogue, template_label: Callable[[ProjectSpec], str] | None = None
    ) -> None:
        """``catalogue`` lists the files the template produces for a spec (a dry-run bake)."""
        self._catalogue = catalogue
        self._label = template_label or (lambda _: "template")

    def propose(self, spec: ProjectSpec, feedback: str = "") -> Plan:
        """Build the standard plan for ``spec``; ``feedback`` is recorded as a risk note."""
        risks = ["Generated code must still be reviewed by the owning team before first release."]
        if spec.data_class.value in {"confidential", "restricted"}:
            risks.append(
                "Data class requires private networking and Key Vault-backed secrets; "
                "the generated Terraform enables both."
            )
        if feedback:
            risks.append(f"Revision requested: {feedback[:200]}")
        return Plan(
            summary=_summary(spec, self._label(spec)),
            spec=spec,
            items=self._catalogue(spec),
            tools=TOOLS,
            standards=STANDARDS,
            pipeline_stages=PIPELINE_STAGES,
            risks=tuple(risks),
            source="offline",
        )


class _ModelPlan(BaseModel):
    """Shape Claude must return. Paths are constrained to the standard catalogue."""

    summary: str = Field(description="Three to six sentences for the user, in plain English.")
    item_purposes: dict[str, str] = Field(
        description="Map of file path to a one-sentence purpose, for every path in the catalogue."
    )
    risks: list[str] = Field(
        description="Up to eight concrete risks or caveats the user should know."
    )


class ClaudePlanner:
    """Planner backed by the Claude API with structured output and prompt caching."""

    _SYSTEM = (
        "You are the planning step of a software delivery onboarding agent. You propose; "
        "a named human accepts, revises or rejects. You never execute anything. "
        "Given a project specification and the fixed catalogue of files the verified template "
        "produces, write a short plan summary for an engineer, give each catalogue path a "
        "precise one-sentence purpose tailored to the project, and list concrete risks. "
        "Use only the paths in the catalogue; do not invent paths. Be specific about the "
        "project's domain, data classification and features. No marketing language."
    )

    def __init__(
        self,
        settings: Settings,
        cache: Cache,
        catalogue: Catalogue,
        client: anthropic.Anthropic | None = None,
        template_label: Callable[[ProjectSpec], str] | None = None,
    ) -> None:
        """Create the planner from ``settings``; ``client`` can be injected for tests."""
        self._settings = settings
        self._cache = cache
        self._client = client or anthropic.Anthropic(
            api_key=settings.anthropic_api_key.get_secret_value()
            if settings.anthropic_api_key
            else None,
            timeout=settings.agent_request_timeout_seconds,
            max_retries=2,
        )
        self._fallback = OfflinePlanner(catalogue, template_label)

    def propose(self, spec: ProjectSpec, feedback: str = "") -> Plan:
        """Ask Claude for the plan; fall back to the offline plan on API failure."""
        base = self._fallback.propose(spec, feedback)
        key = cache_key(
            "plan",
            {"spec": spec.model_dump(), "feedback": feedback, "model": self._settings.agent_model},
        )
        cached = self._cache.get(key)
        if cached is not None:
            plan = Plan.model_validate_json(cached)
            return plan.model_copy(update={"source": "cache"})
        with _tracer.start_as_current_span("planner.claude") as span:
            span.set_attribute("gen_ai.request.model", self._settings.agent_model)
            try:
                plan = self._call(spec, feedback, base)
            except (
                anthropic.APIStatusError,
                anthropic.APIConnectionError,
                ValidationError,
                PlannerError,
            ) as exc:
                _log.warning("planner.claude_failed_using_offline", error=type(exc).__name__)
                span.record_exception(exc)
                return base
        self._cache.set(key, plan.model_dump_json())
        return plan

    def _system_blocks(self, base: Plan) -> list[TextBlockParam]:
        """Stable prefix: instructions plus the standards catalogue, cached for an hour.

        Prompt caching is a prefix match, so everything that does not change between
        requests (instructions, tools, standards, pipeline stages) goes first and carries the
        cache breakpoint; the per-request specification follows in the user turn.
        """
        static = (
            f"Tools: {', '.join(base.tools)}\nStandards: {', '.join(base.standards)}\n"
            f"Pipeline stages: {', '.join(base.pipeline_stages)}\n"
        )
        return [
            {"type": "text", "text": self._SYSTEM},
            {"type": "text", "text": static, "cache_control": {"type": "ephemeral", "ttl": "1h"}},
        ]

    def _call(self, spec: ProjectSpec, feedback: str, base: Plan) -> Plan:
        catalogue = "\n".join(f"- {i.path} [{i.category}]: {i.purpose}" for i in base.items)
        user = (
            f"Project specification (JSON):\n{spec.model_dump_json(indent=2)}\n\n"
            f"Catalogue of files the generator will produce:\n{catalogue}\n"
        )
        if feedback:
            user += f"\nThe user reviewed an earlier plan and asked for this change: {feedback}\n"
        response = self._client.messages.parse(
            model=self._settings.agent_model,
            max_tokens=self._settings.agent_max_tokens,
            system=self._system_blocks(base),
            messages=[{"role": "user", "content": user}],
            output_format=_ModelPlan,
            output_config={"effort": self._settings.agent_effort},
        )
        if response.stop_reason == "refusal":
            msg = "model declined to plan this request"
            raise PlannerError(msg)
        parsed = response.parsed_output
        if parsed is None:
            msg = "model returned no structured plan"
            raise PlannerError(msg)
        _log.info(
            "planner.claude_ok",
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cache_read=response.usage.cache_read_input_tokens,
        )
        items = tuple(
            PlanItem(
                path=i.path,
                category=i.category,
                purpose=parsed.item_purposes.get(i.path, i.purpose)[:300],
            )
            for i in base.items
        )
        return base.model_copy(
            update={
                "summary": parsed.summary[:1500],
                "items": items,
                "risks": tuple(r[:300] for r in parsed.risks[:8]) or base.risks,
                "source": "claude",
            }
        )


def build_planner(
    settings: Settings,
    cache: Cache,
    catalogue: Catalogue,
    template_label: Callable[[ProjectSpec], str] | None = None,
) -> Planner:
    """Pick the planner for the current configuration."""
    if settings.live_planning_enabled:
        return ClaudePlanner(settings, cache, catalogue, template_label=template_label)
    _log.info("planner.offline_mode")
    return OfflinePlanner(catalogue, template_label)


def _summary(spec: ProjectSpec, template: str) -> str:
    kind = {
        ProjectKind.SERVICE: "a FastAPI HTTP service",
        ProjectKind.CLI: "a command-line tool",
        ProjectKind.LIBRARY: "an importable library",
        ProjectKind.WORKER: "a background worker",
    }[spec.kind]
    return (
        f"Create {spec.name}, {kind} in Python {spec.python_version} for {spec.owner}, "
        f"classified {spec.data_class.value}. The project follows the Python standards "
        f"(src layout, Ruff, mypy strict, pytest with coverage, Bandit, pip-audit), ships a "
        f"hardened container, a Helm chart, Terraform for Azure and a GitHub Actions pipeline "
        f"with quality, security and deployment stages for dev, test and prod. "
        f"Files come from the verified template {template}. Description: {spec.description}"
    )
