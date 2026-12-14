"""Deterministic intent inference from the user's prompt.

The prompt is parsed with rules first: language, project kind, data class and
a candidate project name are extracted from the text. Whatever cannot be
inferred becomes a clarifying question with options. This keeps the first
exchange free of model calls and makes the questions predictable.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from enum import StrEnum

from pydantic import BaseModel, Field
from slugify import slugify

from onboarding_agent.models import (
    MAX_NAME_LEN,
    PROJECT_NAME_RE,
    SUPPORTED_LANGUAGES,
    DataClass,
    Language,
    ProjectKind,
    ProjectSpec,
    Question,
)

_LANGUAGE_HINTS: Mapping[Language, tuple[str, ...]] = {
    Language.PYTHON: ("python", "fastapi", "django", "flask", "py "),
    Language.JAVA: ("java", "spring", "kotlin", "maven", "gradle"),
    Language.TYPESCRIPT: ("typescript", "angular", "nestjs", " ts "),
    Language.NODE: ("node", "nodejs", "express", "javascript"),
}
_KIND_HINTS: Mapping[ProjectKind, tuple[str, ...]] = {
    ProjectKind.CLI: ("cli", "command line", "command-line", "tool"),
    ProjectKind.LIBRARY: ("library", "package", "sdk"),
    ProjectKind.WORKER: ("worker", "consumer", "scheduler", "batch", "cron", "queue"),
    ProjectKind.SERVICE: ("service", "api", "microservice", "backend", "rest", "endpoint", "web"),
}
_DATA_HINTS: Mapping[DataClass, tuple[str, ...]] = {
    DataClass.RESTRICTED: ("restricted", "secret", "export controlled", "pii"),
    DataClass.CONFIDENTIAL: ("confidential", "sensitive", "customer data", "personal"),
    DataClass.PUBLIC: ("public", "open source", "open-source"),
    DataClass.INTERNAL: ("internal",),
}
_NAME_PATTERNS = (
    re.compile(
        r"(?:named|called|name is|name:)\s+[\"'`]?([A-Za-z][\w\- ]{1,60}?)[\"'`]?(?=[\s,.;]|$)"
    ),
    re.compile(
        r"(?:project|service|app|application|tool|library)\s+[\"'`]([A-Za-z][\w\- ]{1,60})[\"'`]"
    ),
    re.compile(
        r"(?:onboard|create|build|start|bootstrap|scaffold)\s+(?:a |an |the |new )*"
        r"([A-Za-z][\w\-]{1,40})\s+(?:service|api|app|project|tool|library|worker)"
    ),
)
_GENERIC_WORDS = frozenset(
    {
        "python",
        "java",
        "node",
        "typescript",
        "new",
        "service",
        "api",
        "app",
        "project",
        "fastapi",
        "simple",
        "small",
        "rest",
    }
)

LANGUAGE_QUESTION = Question(
    key="language",
    text="Which language is the project in?",
    options=tuple(lang.value for lang in Language),
)
KIND_QUESTION = Question(
    key="kind",
    text="What kind of Python project is it?",
    options=tuple(kind.value for kind in ProjectKind),
)
NAME_QUESTION = Question(
    key="name",
    text="What should the project be called? (kebab-case, for example payments-ledger)",
    options=("let the agent infer it",),
    allow_free_text=True,
)
DATA_QUESTION = Question(
    key="data_class",
    text="Which data classification applies?",
    options=tuple(dc.value for dc in DataClass),
)


class IntentDraft(BaseModel):
    """Partially resolved intent plus the questions still open."""

    language: Language | None = None
    kind: ProjectKind | None = None
    name: str | None = None
    data_class: DataClass | None = None
    description: str
    features: tuple[str, ...] = ()
    questions: tuple[Question, ...] = Field(default=())
    unsupported_language: Language | None = None

    def is_complete(self) -> bool:
        """True when a :class:`ProjectSpec` can be built without further questions."""
        return not self.questions and self.unsupported_language is None

    def to_spec(self, owner: str = "platform-team") -> ProjectSpec:
        """Build the resolved specification. Requires :meth:`is_complete`."""
        if not self.is_complete() or self.language is None or self.name is None:
            msg = "intent is not complete"
            raise ValueError(msg)
        return ProjectSpec(
            name=self.name,
            language=self.language,
            kind=self.kind or ProjectKind.SERVICE,
            description=self.description,
            owner=owner,
            data_class=self.data_class or DataClass.INTERNAL,
            features=self.features,
        )


def _first_hint[T](text: str, table: Mapping[T, tuple[str, ...]]) -> T | None:
    padded = f" {text} "
    for key, hints in table.items():
        if any(h in padded for h in hints):
            return key
    return None


def _extract_name(prompt: str) -> str | None:
    for pattern in _NAME_PATTERNS:
        match = pattern.search(prompt)
        if match:
            candidate = normalise_name(match.group(1))
            if candidate and candidate not in _GENERIC_WORDS:
                return candidate
    return None


def normalise_name(raw: str) -> str | None:
    """Turn free text into a valid kebab-case project name, or ``None``."""
    slug = slugify(raw, lowercase=True, max_length=MAX_NAME_LEN, word_boundary=True)
    slug = re.sub(r"^[^a-z]+", "", slug)
    return slug if slug and PROJECT_NAME_RE.match(slug) else None


def _extract_features(lower: str) -> tuple[str, ...]:
    known = {
        "postgres": ("postgres", "postgresql"),
        "redis": ("redis", "cache"),
        "kafka": ("kafka", "event stream"),
        "auth": ("oauth", "authentication", "jwt", "sso"),
        "scheduler": ("schedule", "cron"),
        "openapi-client": ("client sdk", "openapi client"),
    }
    return tuple(name for name, hints in known.items() if any(h in lower for h in hints))


def _resolve_name(prompt: str, answers: Mapping[str, str], kind: ProjectKind | None) -> str | None:
    """Pick the project name from an explicit answer, the prompt, or a theme word."""
    raw_name = answers.get("name")
    delegated = raw_name == NAME_QUESTION.options[0]
    if raw_name and not delegated:
        answered = normalise_name(raw_name)
        if answered is not None:
            return answered
    extracted = _extract_name(prompt)
    if extracted is not None:
        return extracted
    if delegated and kind is not None:
        return f"{kind.value}-{_theme_word(prompt.lower())}"
    return None


def _open_questions(
    language: Language | None,
    kind: ProjectKind | None,
    data_class: DataClass | None,
    name: str | None,
    name_answered: bool,
) -> tuple[Question, ...]:
    """Questions still needed before a specification can be built."""
    if language is None:
        return (LANGUAGE_QUESTION,)
    if language not in SUPPORTED_LANGUAGES:
        return ()
    missing = [
        q for q, value in ((KIND_QUESTION, kind), (DATA_QUESTION, data_class)) if value is None
    ]
    if name is None and not name_answered:
        missing.append(NAME_QUESTION)
    return tuple(missing)


def infer_intent(prompt: str, answers: Mapping[str, str] | None = None) -> IntentDraft:
    """Infer as much as possible from ``prompt`` and prior ``answers``.

    Args:
        prompt: The user's free-text request.
        answers: Answers to earlier clarifying questions, keyed by question key.

    Returns:
        A draft with any remaining questions attached.
    """
    answers = dict(answers or {})
    lower = prompt.lower()
    language = _coerce(Language, answers.get("language")) or _first_hint(lower, _LANGUAGE_HINTS)
    kind = _coerce(ProjectKind, answers.get("kind")) or _first_hint(lower, _KIND_HINTS)
    data_class = _coerce(DataClass, answers.get("data_class")) or _first_hint(lower, _DATA_HINTS)
    name = _resolve_name(prompt, answers, kind)
    unsupported = language if language is not None and language not in SUPPORTED_LANGUAGES else None
    return IntentDraft(
        language=language,
        kind=kind,
        name=name,
        data_class=data_class,
        description=_safe_description(prompt),
        features=_extract_features(lower),
        questions=_open_questions(language, kind, data_class, name, "name" in answers),
        unsupported_language=unsupported,
    )


def _safe_description(prompt: str) -> str:
    """One-line description without template delimiters (the template engine renders it)."""
    text = re.sub(r"\s+", " ", prompt).strip()
    for marker in ("{{", "}}", "{%", "%}", "{#", "#}"):
        text = text.replace(marker, " ")
    return re.sub(r"\s+", " ", text).strip()[:500] or "project"


def _theme_word(lower: str) -> str:
    words: list[str] = [w for w in re.findall(r"[a-z]{4,}", lower) if w not in _GENERIC_WORDS]
    stop = {
        "with",
        "that",
        "this",
        "from",
        "into",
        "want",
        "need",
        "should",
        "please",
        "onboard",
        "create",
        "build",
    }
    for word in words:
        if word not in stop:
            return word
    return "app"


def _coerce[E: StrEnum](enum_cls: type[E], value: str | None) -> E | None:
    if value is None:
        return None
    try:
        return enum_cls(value.strip().lower())
    except ValueError:
        return None
