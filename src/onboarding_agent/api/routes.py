"""Versioned API routes.

The routes are thin: validate, call the harness, project the result. Harness
errors become 409 (wrong state) or 400 (bad input); nothing else is exposed.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse

from onboarding_agent.api.schemas import (
    AnswerRequest,
    DecisionRequest,
    ErrorResponse,
    SessionResponse,
    StartSessionRequest,
)
from onboarding_agent.harness import Harness, HarnessError
from onboarding_agent.models import SessionState

router = APIRouter(
    prefix="/api/v1",
    tags=["onboarding"],
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)


def get_harness(request: Request) -> Harness:
    """Dependency: the process-wide harness stored on the app state."""
    harness: Harness = request.app.state.harness
    return harness


def publish_available(request: Request) -> bool:
    """Dependency: whether a publisher is configured."""
    return bool(request.app.state.publish_available)


HarnessDep = Annotated[Harness, Depends(get_harness)]
PublishDep = Annotated[bool, Depends(publish_available)]


def _actor(request: Request) -> str:
    """Identity of the caller. Behind the ingress this is the authenticated user header."""
    return request.headers.get("x-forwarded-user") or request.headers.get("x-user") or "user"


def _state_error(exc: HarnessError) -> HTTPException:
    text = str(exc)
    code = (
        status.HTTP_404_NOT_FOUND
        if "not found" in text
        else status.HTTP_409_CONFLICT
        if "expected" in text
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(status_code=code, detail=text)


@router.post("/sessions", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
async def start_session(
    body: StartSessionRequest, request: Request, harness: HarnessDep, publish: PublishDep
) -> SessionResponse:
    """Start from an intent. Returns clarifying questions or a proposed plan."""
    try:
        session = harness.start(body.prompt, actor=_actor(request))
    except HarnessError as exc:
        raise _state_error(exc) from exc
    return SessionResponse.from_session(session, publish_available=publish)


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str, harness: HarnessDep, publish: PublishDep) -> SessionResponse:
    """Current state of a session."""
    try:
        session = harness.get(session_id)
    except HarnessError as exc:
        raise _state_error(exc) from exc
    return SessionResponse.from_session(session, publish_available=publish)


@router.post("/sessions/{session_id}/answers", response_model=SessionResponse)
async def answer(
    session_id: str, body: AnswerRequest, request: Request, harness: HarnessDep, publish: PublishDep
) -> SessionResponse:
    """Answer clarifying questions."""
    try:
        session = harness.answer(session_id, body.answers, actor=_actor(request))
    except HarnessError as exc:
        raise _state_error(exc) from exc
    return SessionResponse.from_session(session, publish_available=publish)


@router.post("/sessions/{session_id}/decision", response_model=SessionResponse)
async def decide(
    session_id: str,
    body: DecisionRequest,
    request: Request,
    harness: HarnessDep,
    publish: PublishDep,
) -> SessionResponse:
    """Accept (generates the project), revise (new proposal) or reject."""
    try:
        session = harness.decide(session_id, body.to_decision(), actor=_actor(request))
    except HarnessError as exc:
        raise _state_error(exc) from exc
    return SessionResponse.from_session(session, publish_available=publish)


@router.post("/sessions/{session_id}/publish", response_model=SessionResponse)
async def publish_session(
    session_id: str, request: Request, harness: HarnessDep, publish: PublishDep
) -> SessionResponse:
    """Push the generated project to GitHub."""
    try:
        session = harness.publish(session_id, actor=_actor(request))
    except HarnessError as exc:
        raise _state_error(exc) from exc
    return SessionResponse.from_session(session, publish_available=publish)


@router.get("/sessions/{session_id}/download", response_class=FileResponse)
async def download(session_id: str, harness: HarnessDep) -> FileResponse:
    """Download the generated project as a zip archive."""
    try:
        session = harness.get(session_id)
    except HarnessError as exc:
        raise _state_error(exc) from exc
    if session.artifact is None or session.state not in {
        SessionState.GENERATED,
        SessionState.PUBLISHED,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="project not generated yet"
        )
    name = session.plan.spec.name if session.plan else "project"
    return FileResponse(
        session.artifact.archive_path, media_type="application/zip", filename=f"{name}.zip"
    )
