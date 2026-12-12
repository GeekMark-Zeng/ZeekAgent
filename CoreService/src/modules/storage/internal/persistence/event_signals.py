"""One-shot, scope-specific wakeups. The durable event log remains the only payload source."""

import asyncio
from dataclasses import dataclass
from functools import cached_property
from urllib.parse import quote
from weakref import WeakValueDictionary

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import sha256_hex


@dataclass(frozen=True)
class EventScope:
    session_id: str | None = None
    run_id: str | None = None
    exclude_deltas: bool = False

    def __post_init__(self) -> None:
        if self.session_id is not None and self.run_id is not None:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Use either session_id or run_id.")
        if self.session_id == "" or self.run_id == "":
            raise ServiceError(ErrorCode.INVALID_REQUEST, "An event scope cannot be empty.")

    @cached_property
    def digest(self) -> str:
        value = {"session_id": self.session_id, "run_id": self.run_id}
        # Existing complete-stream cursors keep their original signed scope.
        return sha256_hex({**value, **({"exclude_deltas": True} if self.exclude_deltas else {})})

    @property
    def snapshot_url(self) -> str:
        if self.run_id is not None:
            return f"/api/v1/runs/{quote(self.run_id, safe='')}/snapshot"
        if self.session_id is not None:
            return f"/api/v1/sessions/{quote(self.session_id, safe='')}"
        return "/api/v1/sessions"


ALL_EVENTS = EventScope()
NON_DELTAS = EventScope(exclude_deltas=True)


class EventChanges:
    """Collect routing keys once per transaction, independent of the subscriber count."""

    def __init__(self) -> None:
        self.scopes: set[EventScope] = set()

    def record(self, event: EventDraft) -> None:
        self.scopes.add(ALL_EVENTS)
        delta = event.type.endswith(".delta")
        if not delta:
            self.scopes.add(NON_DELTAS)
        if event.run_id:
            self.scopes.add(EventScope(run_id=event.run_id))
            if not delta:
                self.scopes.add(EventScope(run_id=event.run_id, exclude_deltas=True))
        if event.session_id:
            self.scopes.add(EventScope(session_id=event.session_id))
            if not delta:
                self.scopes.add(EventScope(session_id=event.session_id, exclude_deltas=True))


class CommitSignals:
    """Subscribers sharing a scope share a pulse, but never a cursor or a read transaction."""

    def __init__(self) -> None:
        self._waiting: WeakValueDictionary[EventScope, asyncio.Event] = WeakValueDictionary()

    def next_commit(self, scope: EventScope) -> asyncio.Event:
        signal = self._waiting.get(scope)
        if signal is None:
            signal = asyncio.Event()
            self._waiting[scope] = signal
        return signal

    def publish(self, changes: EventChanges) -> None:
        for scope in changes.scopes:
            signal = self._waiting.pop(scope, None)
            if signal is not None:
                signal.set()
