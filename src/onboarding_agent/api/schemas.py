"""Request and response schemas for the HTTP API.

Every payload is bounded and validated here so the harness only ever sees
clean input, and every response is an explicit schema so nothing internal
leaks by accident.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from onboarding_agent.models import (
    Decision,
    GeneratedArtifact,
    Plan,
    Question,
    Session,
    SessionState,
)


class StartSessionRequest(BaseModel):
    """The user's intent in plain language."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    prompt: Annotated[str, Field(min_length=1, max_length=20000, description="What you want to do")]


class AnswerRequest(BaseModel):
    """Answers to clarifying questions, keyed by question key."""

    model_config = ConfigDict(extra="forbid")

    answers: dict[str, Annotated[str, Field(max_length=500)]] = Field(min_length=1, max_length=10)


class DecisionRequest(BaseModel):
    """Accept, revise or reject the proposed plan."""

    model_config = ConfigDict(extra="forbid")

    verdict: str = Field(pattern=r"^(accept|revise|reject)$")
    comment: Annotated[str, Field(max_length=2000)] = ""
    changes: dict[str, Annotated[str, Field(max_length=500)]] = Field(
        default_factory=dict, max_length=20
    )

    def to_decision(self) -> Decision:
        """Convert to the domain model."""
        return Decision(verdict=self.verdict, comment=self.comment, changes=self.changes)


class SessionResponse(BaseModel):
    """Public view of a session."""

    id: str
    state: SessionState
    revision: int
    questions: tuple[Question, ...]
    plan: Plan | None
    artifact: GeneratedArtifact | None
    error: str | None
    publish_available: bool

    @classmethod
    def from_session(cls, session: Session, *, publish_available: bool) -> SessionResponse:
        """Project the domain session onto the API schema."""
        return cls(
            id=session.id,
            state=session.state,
            revision=session.revision,
            questions=session.pending_questions,
            plan=session.plan,
            artifact=session.artifact,
            error=session.error,
            publish_available=publish_available,
        )


class ErrorResponse(BaseModel):
    """Uniform error body."""

    detail: str
    request_id: str | None = None


class HealthResponse(BaseModel):
    """Liveness and readiness body."""

    status: str
    version: str
    planner: str
