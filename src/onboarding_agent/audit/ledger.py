"""Append-only audit ledger with a SHA-256 hash chain.

Every consequential step of a session (intent received, plan proposed, human
decision, files generated, publication) is recorded as one JSON line. Each
record carries the hash of the previous record, so tampering with history is
detectable with :meth:`AuditLedger.verify`.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from onboarding_agent.logging_config import get_logger

_GENESIS = "0" * 64
_log = get_logger(__name__)


class AuditEvent(BaseModel):
    """One immutable audit record."""

    sequence: int
    timestamp: str
    session_id: str
    actor: str
    action: str
    details: dict[str, Any] = Field(default_factory=dict)
    previous_hash: str
    hash: str = ""

    def payload(self) -> str:
        """Canonical JSON of the record without its own hash."""
        data = self.model_dump(exclude={"hash"})
        return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)

    def compute_hash(self) -> str:
        """SHA-256 over the canonical payload."""
        return hashlib.sha256(self.payload().encode("utf-8")).hexdigest()


class AuditLedger:
    """Thread-safe JSONL ledger. One instance per process."""

    def __init__(self, path: Path, *, mirror_to_log: bool = True) -> None:
        """Open or create the ledger file at ``path``.

        Args:
            path: JSONL file; created on first write.
            mirror_to_log: Also emit every record on the ``audit`` logger.
        """
        self._path = path
        self._lock = threading.Lock()
        self._mirror = mirror_to_log
        self._sequence, self._last_hash = self._load_tail()

    @property
    def path(self) -> Path:
        """Location of the ledger file."""
        return self._path

    def _load_tail(self) -> tuple[int, str]:
        if not self._path.exists():
            return 0, _GENESIS
        last: AuditEvent | None = None
        with self._path.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last = AuditEvent.model_validate_json(line)
        if last is None:
            return 0, _GENESIS
        return last.sequence, last.hash

    def record(
        self,
        session_id: str,
        actor: str,
        action: str,
        **details: Any,
    ) -> AuditEvent:
        """Append a record and return it.

        Args:
            session_id: Session the action belongs to.
            actor: ``"user"``, ``"agent"``, ``"system"`` or a user identifier.
            action: Short verb phrase, for example ``"plan.proposed"``.
            **details: JSON-serialisable context. Secrets must not be passed.
        """
        with self._lock:
            event = AuditEvent(
                sequence=self._sequence + 1,
                timestamp=datetime.now(UTC).isoformat(),
                session_id=session_id,
                actor=actor,
                action=action,
                details=details,
                previous_hash=self._last_hash,
            )
            event.hash = event.compute_hash()
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(event.model_dump_json() + "\n")
            self._sequence = event.sequence
            self._last_hash = event.hash
        if self._mirror:
            _log.info("audit", **event.model_dump())
        return event

    def events(self, session_id: str | None = None) -> list[AuditEvent]:
        """Return all records, optionally filtered by session."""
        if not self._path.exists():
            return []
        with self._path.open(encoding="utf-8") as fh:
            found = [AuditEvent.model_validate_json(ln) for ln in fh if ln.strip()]
        return [e for e in found if session_id is None or e.session_id == session_id]

    def verify(self) -> bool:
        """Check the hash chain end to end. Returns ``True`` when intact."""
        previous = _GENESIS
        for event in self.events():
            if event.previous_hash != previous or event.compute_hash() != event.hash:
                return False
            previous = event.hash
        return True
