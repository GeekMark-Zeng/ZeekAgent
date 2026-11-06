"""Bounded, durable event replay with signed scope-bound cursors."""

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote

from anyio import CancelScope
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import StoredEvent
from zeekagent.domain.serialization import canonical_json, sha256_hex
from zeekagent.modules.storage.internal.persistence import tables as tables
from zeekagent.modules.storage.internal.persistence.transactions import Database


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

    @property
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


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


@dataclass(frozen=True)
class EventWindow:
    epoch: str
    signing_key: bytes
    floor: int
    head: int

    def cursor(self, scope: EventScope, sequence: int) -> str:
        payload = _encode(
            canonical_json(
                {"v": 1, "epoch": self.epoch, "sequence": sequence, "scope": scope.digest}
            ).encode("utf-8")
        )
        signature = _encode(hmac.digest(self.signing_key, payload.encode("ascii"), "sha256"))
        return f"{payload}.{signature}"

    def expired(self, scope: EventScope) -> ServiceError:
        return ServiceError(
            ErrorCode.EVENT_CURSOR_EXPIRED,
            "The event cursor is outside the retained event window. Reload the scope snapshot.",
            410,
            details={
                "snapshot_url": scope.snapshot_url,
                "earliest_cursor": self.cursor(scope, self.floor),
            },
        )

    def position(self, scope: EventScope, cursor: str) -> int:
        try:
            if len(cursor) > 2048:
                raise ValueError("Cursor is too long.")
            payload, signature = cursor.split(".")
            claims = json.loads(_decode(payload))
            if (
                not isinstance(claims, dict)
                or set(claims) != {"v", "epoch", "sequence", "scope"}
                or type(claims["v"]) is not int
                or claims["v"] != 1
                or type(claims["sequence"]) is not int
                or claims["sequence"] < 0
                or not isinstance(claims["epoch"], str)
                or not isinstance(claims["scope"], str)
            ):
                raise ValueError("Invalid cursor claims.")
            if claims["epoch"] != self.epoch:
                raise self.expired(scope)
            expected = hmac.digest(self.signing_key, payload.encode("ascii"), hashlib.sha256)
            if not hmac.compare_digest(expected, _decode(signature)):
                raise ValueError("Invalid cursor signature.")
            if claims["scope"] != scope.digest or claims["sequence"] > self.head:
                raise ValueError("Invalid cursor scope or sequence.")
            sequence: int = claims["sequence"]
            if sequence < self.floor:
                raise self.expired(scope)
            return sequence
        except (ValueError, TypeError, UnicodeError, binascii.Error) as exc:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Invalid event cursor for this scope."
            ) from exc


async def event_window(connection: AsyncConnection) -> EventWindow:
    values = dict(
        (
            await connection.execute(
                select(tables.service_meta.c.key, tables.service_meta.c.value_json).where(
                    tables.service_meta.c.key.in_(
                        ["event_epoch", "event_signing_key", "event_retention_floor"]
                    )
                )
            )
        )
        .tuples()
        .all()
    )
    epoch = values.get("event_epoch")
    key = values.get("event_signing_key")
    floor = values.get("event_retention_floor", 0)
    if not isinstance(epoch, str) or not isinstance(key, str) or type(floor) is not int:
        raise RuntimeError("Event metadata has not been initialized.")
    # This is our AUTOINCREMENT table, not a framework-owned table. The head survives pruning.
    head = await connection.scalar(
        text("SELECT seq FROM sqlite_sequence WHERE name = :name"), {"name": "zeek_events"}
    )
    return EventWindow(epoch, _decode(key), floor, int(head or 0))


@dataclass(frozen=True)
class EventBatch:
    events: tuple[StoredEvent, ...]
    cursor: str
    window: EventWindow


class EventLog:
    def __init__(self, database: Database, *, batch_size: int = 128) -> None:
        if not 1 <= batch_size <= 1000:
            raise ValueError("The event batch size must be between 1 and 1000.")
        self.database = database
        self.batch_size = batch_size

    @asynccontextmanager
    async def _snapshot(self) -> AsyncIterator[AsyncConnection]:
        # Finish this bounded read and its cleanup before honoring ASGI level cancellation.
        # No network send or subscriber wait occurs while this scope is shielded.
        with CancelScope(shield=True):
            async with self.database.engine.connect() as connection:
                await connection.exec_driver_sql("BEGIN")
                yield connection

    async def start(
        self, scope: EventScope, *, cursor: str | None, initial: Literal["tail", "replay"]
    ) -> str:
        async with self._snapshot() as connection:
            window = await event_window(connection)
            if cursor is not None:
                window.position(scope, cursor)
                return cursor
            return window.cursor(scope, window.head if initial == "tail" else window.floor)

    async def read(self, scope: EventScope, cursor: str) -> EventBatch:
        async with self._snapshot() as connection:
            window = await event_window(connection)
            position = window.position(scope, cursor)
            from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions

            query = select(tables.events).where(
                tables.events.c.sequence > position,
                (tables.events.c.type == "configuration.changed")
                | ~select(sessions.c.id)
                .where(
                    sessions.c.id == tables.events.c.session_id, sessions.c.deleted_at.is_not(None)
                )
                .exists(),
            )
            if scope.session_id is not None:
                query = query.where(tables.events.c.session_id == scope.session_id)
            if scope.run_id is not None:
                query = query.where(tables.events.c.run_id == scope.run_id)
            if scope.exclude_deltas:
                query = query.where(~tables.events.c.type.endswith(".delta"))
            rows = (
                (
                    await connection.execute(
                        query.order_by(tables.events.c.sequence).limit(self.batch_size)
                    )
                )
                .mappings()
                .all()
            )
            events = tuple(
                StoredEvent.model_validate(
                    {
                        **{
                            key: value
                            for key, value in row.items()
                            if key not in {"epoch", "payload_json", "committed_at"}
                        },
                        "payload": row["payload_json"],
                        "timestamp": row["committed_at"],
                    }
                )
                for row in rows
            )
            # Advancing the internal scan past unrelated rows does not invent an event frame.
            next_position = events[-1].sequence if len(events) == self.batch_size else window.head
            return EventBatch(events, window.cursor(scope, next_position), window)

    async def follow(
        self, scope: EventScope, cursor: str, *, heartbeat_seconds: float = 15
    ) -> AsyncGenerator[tuple[StoredEvent, str] | None, None]:
        if heartbeat_seconds <= 0:
            raise ValueError("The heartbeat interval must be positive.")
        while True:
            notification = self.database.events_committed
            batch = await self.read(scope, cursor)
            for event in batch.events:
                yield event, batch.window.cursor(scope, event.sequence)
            cursor = batch.cursor
            if len(batch.events) == self.batch_size:
                continue
            try:
                async with asyncio.timeout(heartbeat_seconds):
                    await notification.wait()
            except TimeoutError:
                yield None

    async def prune(self, before: datetime) -> int:
        if before.tzinfo is None:
            raise ValueError("Event retention requires an aware timestamp.")
        async with self.database.transaction() as transaction:
            window = await event_window(transaction.connection)
            first_retained = await transaction.connection.scalar(
                select(func.min(tables.events.c.sequence)).where(
                    tables.events.c.committed_at >= before.astimezone(UTC).isoformat()
                )
            )
            floor = window.head if first_retained is None else int(first_retained) - 1
            floor = max(window.floor, floor)
            result = await transaction.connection.execute(
                delete(tables.events).where(tables.events.c.sequence <= floor)
            )
            await transaction.connection.execute(
                insert(tables.service_meta)
                .values(key="event_retention_floor", value_json=floor)
                .on_conflict_do_update(
                    index_elements=[tables.service_meta.c.key], set_={"value_json": floor}
                )
            )
            return result.rowcount
