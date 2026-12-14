"""Domain models shared by the planner, harness, API and generators.

Everything crossing a boundary (user input, model output, files written) is a
validated Pydantic model. The plan the agent proposes is the single artefact
the user accepts or revises before anything is generated.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TEMPLATE_DELIMITERS = ("{{", "{%", "{#")
PROJECT_NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
MAX_NAME_LEN = 50
MAX_FEATURE_LEN = 60
MAX_CHANGE_VALUE_LEN = 500


class Language(StrEnum):
    """Languages the agent knows about. Only Python is implemented in this iteration."""

    PYTHON = "python"
    JAVA = "java"
    NODE = "node"
    TYPESCRIPT = "typescript"


SUPPORTED_LANGUAGES: frozenset[Language] = frozenset({Language.PYTHON})


class ProjectKind(StrEnum):
    """Shape of the Python project to generate."""

    SERVICE = "service"  # FastAPI HTTP service
    CLI = "cli"  # command-line tool
    LIBRARY = "library"  # importable package
    WORKER = "worker"  # queue or schedule driven worker


class DataClass(StrEnum):
    """Data classification driving security defaults."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class SessionState(StrEnum):
    """Harness state machine."""

    INTAKE = "intake"
    CLARIFYING = "clarifying"
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    GENERATING = "generating"
    GENERATED = "generated"
    PUBLISHED = "published"
    REJECTED = "rejected"
    FAILED = "failed"


class Question(BaseModel):
    """A clarifying question with the options the UI should offer."""

    model_config = ConfigDict(frozen=True)

    key: str = Field(pattern=r"^[a-z_]+$")
    text: str = Field(min_length=3, max_length=300)
    options: tuple[str, ...] = Field(min_length=1, max_length=8)
    allow_free_text: bool = False


class ProjectSpec(BaseModel):
    """What the user wants, fully resolved."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=2, max_length=MAX_NAME_LEN)]
    language: Language
    kind: ProjectKind = ProjectKind.SERVICE
    description: Annotated[str, Field(min_length=3, max_length=500)]
    owner: Annotated[str, Field(min_length=2, max_length=100)] = "platform-team"
    data_class: DataClass = DataClass.INTERNAL
    python_version: str = Field(default="3.12", pattern=r"^3\.(1[2-9])$")
    features: tuple[str, ...] = Field(default=(), max_length=20)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        if not PROJECT_NAME_RE.match(value):
            msg = "project name must be kebab-case: lowercase letters, digits and single hyphens"
            raise ValueError(msg)
        return value

    @field_validator("description", "owner")
    @classmethod
    def _no_template_syntax(cls, value: str) -> str:
        """Free text is rendered by the template engine; keep Jinja delimiters out of it."""
        if any(marker in value for marker in TEMPLATE_DELIMITERS):
            msg = "text must not contain template delimiters such as {{ or {%"
            raise ValueError(msg)
        return value

    @field_validator("features")
    @classmethod
    def _clean_features(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(dict.fromkeys(f.strip().lower() for f in value if f.strip()))
        if any(len(f) > MAX_FEATURE_LEN for f in cleaned):
            msg = "feature names must be 60 characters or fewer"
            raise ValueError(msg)
        return cleaned

    @property
    def package_name(self) -> str:
        """Python import name derived from the project name."""
        return self.name.replace("-", "_")


class PlanItem(BaseModel):
    """One thing the agent will create."""

    model_config = ConfigDict(frozen=True)

    path: Annotated[str, Field(min_length=1, max_length=200)]
    purpose: Annotated[str, Field(min_length=3, max_length=300)]
    category: str = Field(
        pattern=r"^(source|tests|quality|security|ci|container|deploy|infra|docs|config)$"
    )

    @field_validator("path")
    @classmethod
    def _safe_relative_path(cls, value: str) -> str:
        if value.startswith(("/", "\\")) or ".." in value.split("/") or ":" in value:
            msg = "plan paths must be relative and must not escape the project"
            raise ValueError(msg)
        return value


class Plan(BaseModel):
    """The proposal shown to the user before generation."""

    summary: Annotated[str, Field(min_length=10, max_length=1500)]
    spec: ProjectSpec
    items: tuple[PlanItem, ...] = Field(min_length=1, max_length=120)
    tools: tuple[str, ...] = Field(min_length=1, max_length=40)
    standards: tuple[str, ...] = Field(min_length=1, max_length=40)
    pipeline_stages: tuple[str, ...] = Field(min_length=1, max_length=30)
    risks: tuple[str, ...] = Field(default=(), max_length=20)
    source: str = Field(default="offline", pattern=r"^(offline|claude|cache)$")

    @model_validator(mode="after")
    def _unique_paths(self) -> Plan:
        paths = [i.path for i in self.items]
        if len(paths) != len(set(paths)):
            msg = "plan items must have unique paths"
            raise ValueError(msg)
        return self


class Decision(BaseModel):
    """The human gate: accept, revise with changes, or reject."""

    model_config = ConfigDict(frozen=True)

    verdict: str = Field(pattern=r"^(accept|revise|reject)$")
    comment: Annotated[str, Field(max_length=2000)] = ""
    changes: dict[str, str] = Field(default_factory=dict, max_length=20)

    @field_validator("changes")
    @classmethod
    def _bounded_changes(cls, value: dict[str, str]) -> dict[str, str]:
        for key, val in value.items():
            if not re.fullmatch(r"[a-z_]{1,40}", key) or len(val) > MAX_CHANGE_VALUE_LEN:
                msg = "changes must map short snake_case keys to values of 500 chars or fewer"
                raise ValueError(msg)
        return value


class GeneratedArtifact(BaseModel):
    """Where the generated project ended up."""

    directory: str
    archive_path: str
    file_count: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    repository_url: str | None = None


class Session(BaseModel):
    """One onboarding conversation, from intent to generated project."""

    id: str = Field(default_factory=lambda: uuid4().hex)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: SessionState = SessionState.INTAKE
    prompt: Annotated[str, Field(min_length=1, max_length=20000)]
    answers: dict[str, str] = Field(default_factory=dict)
    pending_questions: tuple[Question, ...] = ()
    spec: ProjectSpec | None = None
    plan: Plan | None = None
    decisions: tuple[Decision, ...] = ()
    artifact: GeneratedArtifact | None = None
    error: str | None = None
    revision: int = Field(default=0, ge=0)

    def touch(self) -> None:
        """Update the modification timestamp."""
        self.updated_at = datetime.now(UTC)
