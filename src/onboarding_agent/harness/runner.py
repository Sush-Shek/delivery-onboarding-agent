"""The agent harness.

The harness owns the session state machine and enforces the human gate: the
planner may only propose, the generator may only run after an explicit
``accept`` decision, and every transition is written to the audit ledger.
Budgets bound the number of revisions and the size of inputs so a session
cannot loop or grow without limit.

State machine::

    INTAKE -> CLARIFYING -> PROPOSED -> ACCEPTED -> GENERATING -> GENERATED -> PUBLISHED
                  ^            |  ^
                  |            v  | (revise, bounded)
                  +--------- PROPOSED
                               |
                               +--> REJECTED
    any step may end in FAILED
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING

import structlog

from onboarding_agent.agent.intent import infer_intent
from onboarding_agent.logging_config import get_logger
from onboarding_agent.models import (
    SUPPORTED_LANGUAGES,
    Decision,
    Plan,
    Session,
    SessionState,
)
from onboarding_agent.telemetry import get_tracer

if TYPE_CHECKING:
    from onboarding_agent.agent.planner import Planner
    from onboarding_agent.audit import AuditLedger
    from onboarding_agent.generators.python_project import ProjectGenerator
    from onboarding_agent.publish.github import GitHubPublisher

_log = get_logger(__name__)
_tracer = get_tracer(__name__)

MAX_REVISIONS = 5
MAX_ANSWER_LEN = 500


class HarnessError(ValueError):
    """A request that the state machine or budgets do not allow."""


class SessionStore:
    """In-memory session store with TTL eviction. Replace with a database for scale-out."""

    def __init__(self, ttl_seconds: int) -> None:
        """Keep sessions for ``ttl_seconds`` after their last update."""
        self._ttl = ttl_seconds
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def put(self, session: Session) -> None:
        """Insert or replace ``session``."""
        with self._lock:
            self._evict()
            self._sessions[session.id] = session

    def get(self, session_id: str) -> Session | None:
        """Return the session or ``None``."""
        with self._lock:
            self._evict()
            return self._sessions.get(session_id)

    def __len__(self) -> int:
        """Number of live sessions."""
        return len(self._sessions)

    def _evict(self) -> None:
        cutoff = time.time() - self._ttl
        stale = [k for k, s in self._sessions.items() if s.updated_at.timestamp() < cutoff]
        for key in stale:
            del self._sessions[key]


class Harness:
    """Drives a session through intake, proposal, human decision and generation."""

    def __init__(
        self,
        store: SessionStore,
        planner: Planner,
        generator: ProjectGenerator,
        ledger: AuditLedger,
        publisher: GitHubPublisher | None = None,
        max_prompt_chars: int = 4000,
        auto_publish: bool = True,
    ) -> None:
        """Wire the harness.

        Args:
            store: Session persistence.
            planner: Produces plans (Claude or offline).
            generator: Renders the accepted plan into files.
            ledger: Audit ledger receiving every transition.
            publisher: Optional GitHub publisher for the generated project.
            max_prompt_chars: Input budget for the user's prompt.
            auto_publish: Push to the forge as soon as a project is generated.
        """
        self._store = store
        self._planner = planner
        self._generator = generator
        self._ledger = ledger
        self._publisher = publisher
        self._max_prompt = max_prompt_chars
        self._auto_publish = auto_publish

    # ---------------------------------------------------------------- intake
    def start(self, prompt: str, actor: str = "user") -> Session:
        """Create a session from ``prompt`` and advance as far as the input allows."""
        text = prompt.strip()
        if not text:
            msg = "prompt must not be empty"
            raise HarnessError(msg)
        if len(text) > self._max_prompt:
            msg = f"prompt exceeds {self._max_prompt} characters"
            raise HarnessError(msg)
        session = Session(prompt=text)
        structlog.contextvars.bind_contextvars(session_id=session.id)
        self._ledger.record(session.id, actor, "intent.received", prompt_chars=len(text))
        self._store.put(session)
        return self._advance(session, actor)

    def answer(self, session_id: str, answers: Mapping[str, str], actor: str = "user") -> Session:
        """Record answers to clarifying questions and advance."""
        session = self._require(session_id, SessionState.CLARIFYING)
        allowed = {q.key for q in session.pending_questions}
        for key, value in answers.items():
            if key not in allowed:
                msg = f"unexpected answer key: {key}"
                raise HarnessError(msg)
            if len(value) > MAX_ANSWER_LEN:
                msg = f"answer for {key} exceeds {MAX_ANSWER_LEN} characters"
                raise HarnessError(msg)
            session.answers[key] = value.strip()
        self._ledger.record(session.id, actor, "clarification.answered", keys=sorted(answers))
        return self._advance(session, actor)

    def _advance(self, session: Session, actor: str) -> Session:
        with _tracer.start_as_current_span("harness.advance"):
            draft = infer_intent(session.prompt, session.answers)
            supported = ", ".join(sorted(lang.value for lang in SUPPORTED_LANGUAGES))
            if draft.unsupported_language is not None:
                session.state = SessionState.REJECTED
                session.error = (
                    f"{draft.unsupported_language.value} projects are planned for a later "
                    f"iteration; only {supported} is supported now."
                )
                self._ledger.record(
                    session.id,
                    "agent",
                    "intent.unsupported_language",
                    language=draft.unsupported_language.value,
                )
            elif not draft.is_complete():
                session.state = SessionState.CLARIFYING
                session.pending_questions = draft.questions
                self._ledger.record(
                    session.id,
                    "agent",
                    "clarification.asked",
                    keys=[q.key for q in draft.questions],
                )
            else:
                session.pending_questions = ()
                session.spec = draft.to_spec()
                self._propose(session, feedback="")
            session.touch()
            self._store.put(session)
            return session

    # -------------------------------------------------------------- proposal
    def _propose(self, session: Session, feedback: str) -> None:
        if session.spec is None:
            msg = "cannot propose without a specification"
            raise HarnessError(msg)
        with _tracer.start_as_current_span("harness.propose"):
            plan: Plan = self._planner.propose(session.spec, feedback)
        session.plan = plan
        session.state = SessionState.PROPOSED
        self._ledger.record(
            session.id,
            "agent",
            "plan.proposed",
            revision=session.revision,
            source=plan.source,
            item_count=len(plan.items),
            project=plan.spec.name,
        )

    # ------------------------------------------------------------ human gate
    def decide(self, session_id: str, decision: Decision, actor: str = "user") -> Session:
        """Apply the human decision on the proposed plan."""
        session = self._require(session_id, SessionState.PROPOSED)
        session.decisions = (*session.decisions, decision)
        self._ledger.record(
            session.id,
            actor,
            f"plan.{decision.verdict}",
            comment=decision.comment[:500],
            changes=decision.changes,
        )
        if decision.verdict == "reject":
            session.state = SessionState.REJECTED
        elif decision.verdict == "revise":
            self._revise(session, decision)
        else:
            session.state = SessionState.ACCEPTED
            self._generate(session, actor)
        session.touch()
        self._store.put(session)
        return session

    def _revise(self, session: Session, decision: Decision) -> None:
        if session.revision >= MAX_REVISIONS:
            msg = f"revision budget of {MAX_REVISIONS} exhausted; reject and start a new session"
            raise HarnessError(msg)
        if session.spec is None:
            msg = "no specification to revise"
            raise HarnessError(msg)
        updates = {
            k: v
            for k, v in decision.changes.items()
            if k in {"name", "description", "owner", "data_class", "kind"}
        }
        if updates:
            session.spec = session.spec.model_copy(update=updates)
            session.spec = type(session.spec).model_validate(session.spec.model_dump())
        session.revision += 1
        self._propose(session, feedback=decision.comment)

    # ------------------------------------------------------------ generation
    def _generate(self, session: Session, actor: str) -> None:
        if session.plan is None:
            msg = "no accepted plan"
            raise HarnessError(msg)
        session.state = SessionState.GENERATING
        self._store.put(session)
        with _tracer.start_as_current_span("harness.generate"):
            try:
                session.artifact = self._generator.generate(session.id, session.plan)
            except Exception as exc:
                session.state = SessionState.FAILED
                session.error = f"generation failed: {type(exc).__name__}"
                self._ledger.record(
                    session.id, "system", "generation.failed", error=type(exc).__name__
                )
                _log.exception("harness.generation_failed")
                return
        session.state = SessionState.GENERATED
        self._ledger.record(
            session.id,
            "agent",
            "generation.completed",
            files=session.artifact.file_count,
            sha256=session.artifact.sha256,
            accepted_by=actor,
        )
        if self._auto_publish and self._publisher is not None:
            self._store.put(session)
            self._publish_session(session, actor)

    def publish(self, session_id: str, actor: str = "user") -> Session:
        """Push the generated project to GitHub, when a publisher is configured."""
        session = self._require(session_id, SessionState.GENERATED)
        if self._publisher is None:
            msg = "publishing is not configured (set GITHUB_TOKEN and GITHUB_OWNER)"
            raise HarnessError(msg)
        self._publish_session(session, actor)
        self._store.put(session)
        return session

    def _publish_session(self, session: Session, actor: str) -> None:
        if self._publisher is None or session.artifact is None or session.plan is None:
            msg = "nothing to publish"
            raise HarnessError(msg)
        try:
            url = self._publisher.publish(
                session.plan.spec.name, session.artifact.directory, session.plan.spec.description
            )
        except Exception as exc:
            session.error = f"publish failed: {type(exc).__name__}; the archive is still available"
            self._ledger.record(session.id, "system", "publish.failed", error=type(exc).__name__)
            _log.exception("harness.publish_failed")
            return
        session.artifact = session.artifact.model_copy(update={"repository_url": url})
        session.state = SessionState.PUBLISHED
        session.error = None
        self._ledger.record(session.id, actor, "project.published", repository_url=url)
        session.touch()

    # --------------------------------------------------------------- helpers
    def get(self, session_id: str) -> Session:
        """Return the session or raise :class:`HarnessError`."""
        session = self._store.get(session_id)
        if session is None:
            msg = "session not found"
            raise HarnessError(msg)
        return session

    def _require(self, session_id: str, state: SessionState) -> Session:
        session = self.get(session_id)
        if session.state is not state:
            msg = f"session is {session.state.value}; expected {state.value}"
            raise HarnessError(msg)
        return session
