"""Serves the single-page UI. All data flows through the JSON API."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from onboarding_agent import __version__

_TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
ui_router = APIRouter(include_in_schema=False)


@ui_router.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    """Render the onboarding page."""
    return _TEMPLATES.TemplateResponse(
        request, "index.html", {"version": __version__, "planner": request.app.state.planner_mode}
    )
