"""Short business transactions with CAS, idempotency, and a committed event log."""

import asyncio
import re
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any
from weakref import WeakValueDictionary

from pydantic import JsonValue
from sqlalchemy import String, Table, cast, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.sql import ColumnElement

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft, StoredEvent
from zeekagent.domain.hyper_objectives import StartupRecoveryProgress
from zeekagent.domain.mutations import MutationResult as MutationResult
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now
from zeekagent.modules.storage.internal.persistence import tables as tables
from zeekagent.modules.storage.internal.persistence.maintenance_gate import MaintenanceGate


def expected_version(if_match: str | None) -> int:
    if if_match is None:
        raise ServiceError(ErrorCode.VERSION_REQUIRED, "If-Match is required.", 428)
    if not re.fullmatch(r'"[1-9][0-9]*"', if_match):
        raise ServiceError(ErrorCode.INVALID_REQUEST, "If-Match must be a strong resource ETag.")
    return int(if_match[1:-1])


class Transaction:
    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection
        self.has_events = False
        self.may_unblock_runs = False
        self.may_enable_managed_work = False
        self.may_unblock_jobs = False
        self.notification_schedule_changed = False
        self.profile_schedule_changed = False

    async def update_versioned(
        self,
        table: Table,
        resource_id: str,
        version: int,
        values: dict[str, Any],
        *,
        key_column: str = "id",
    ) -> int:
        statement = (
            update(table)
            .where(table.c[key_column] == resource_id, table.c.version == version)
            .values(**values, version=table.c.version + 1)
            .returning(table.c.version)
        )
        updated = (await self.connection.execute(statement)).scalar_one_or_none()
        if updated is not None:
            return int(updated)
        current = await self.connection.scalar(
            select(table.c.version).where(table.c[key_column] == resource_id)
        )
        if current is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Resource not found.", 404)
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The resource version changed.",
            412,
            details={"expected_version": version, "current_version": int(current)},
        )

    async def append_event(self, draft: EventDraft) -> StoredEvent:
        epoch = await database_epoch(self.connection)
        timestamp = utc_now()
        event_id = new_id("evt")
        values = draft.model_dump(mode="json", exclude={"payload"})
        result = await self.connection.execute(
            insert(tables.events)
            .values(
                **values,
                event_id=event_id,
                epoch=epoch,
                payload_json=draft.payload,
                committed_at=timestamp.isoformat(),
            )
            .returning(tables.events.c.sequence)
        )
        self.has_events = True
        return StoredEvent(
            **draft.model_dump(),
            sequence=int(result.scalar_one()),
            event_id=event_id,
            timestamp=timestamp,
        )


Mutation = Callable[[Transaction], Awaitable[MutationResult]]
Preparation = Callable[[], Awaitable[None]]
ResponseProjection = Callable[[MutationResult], ColumnElement[str] | None]


def _saved_response(existing: RowMapping | None, request_hash: str) -> str | None:
    if existing is None:
        return None
    if existing["request_hash"] != request_hash:
        raise ServiceError(
            ErrorCode.IDEMPOTENCY_CONFLICT,
            "This idempotency key was already used for a different request.",
            409,
        )
    return str(existing["response_json"])


def _decode_response(encoded: str) -> MutationResult:
    result = MutationResult.model_validate_json(encoded)
    if result.body.get("deleted_resource"):
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND,
            "The resource for this idempotent request was deleted.",
            410,
        )
    return result


_RESPONSE_TEXT = cast(tables.idempotency.c.response_json, String)
_SAVED_MUTATION = select(tables.idempotency.c.request_hash, _RESPONSE_TEXT.label("response_json"))


def request_fingerprint(
    request: dict[str, JsonValue], semantic_headers: dict[str, str] | None = None
) -> str:
    normalized_headers: dict[str, JsonValue] = {
        name.lower(): value.strip() for name, value in (semantic_headers or {}).items()
    }
    return sha256_hex({"body": request, "headers": normalized_headers})


async def database_epoch(connection: AsyncConnection) -> str:
    value = await connection.scalar(
        select(tables.service_meta.c.value_json).where(tables.service_meta.c.key == "event_epoch")
    )
    if not isinstance(value, str):
        raise RuntimeError("The database epoch is unavailable.")
    return value


async def _require_epoch(connection: AsyncConnection, expected: str | None) -> None:
    if expected is not None and expected != await database_epoch(connection):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The database was restored. Reload the objective before submitting a new request.",
            409,
            details={"reason": "database_epoch_changed"},
        )


_write_scopes: ContextVar[tuple[object, ...]] = ContextVar("zeek_write_scopes", default=())


class Database:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.maintenance = MaintenanceGate()
        self.changed = asyncio.Event()
        self.events_committed = asyncio.Event()
        self.run_queue_changed = asyncio.Event()
        self.job_queue_changed = asyncio.Event()
        self.notification_queue_changed = asyncio.Event()
        self.profile_queue_changed = asyncio.Event()
        self._write_lock = asyncio.Lock()
        self.task_scope_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._writer_token: object | None = None
        self.may_have_managed_work = True
        self.startup_recovery: StartupRecoveryProgress | None = None

    @asynccontextmanager
    async def native_checkpoint_write(self) -> AsyncIterator[None]:
        """Order a native-connection transaction without opening a business transaction."""
        if self._writer_token is not None and self._writer_token in _write_scopes.get():
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Native checkpoint writes cannot nest inside an active business write.",
                409,
            )
        async with self._write_lock:
            marker = object()
            self._writer_token = marker
            scope = _write_scopes.set((*_write_scopes.get(), marker))
            try:
                yield
            finally:
                self._writer_token = None
                _write_scopes.reset(scope)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Transaction]:
        if self._writer_token is not None and self._writer_token in _write_scopes.get():
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Nested write transactions are not supported; reuse the active transaction.",
                409,
            )
        async with self._write_lock:
            marker = object()
            self._writer_token = marker
            scope = _write_scopes.set((*_write_scopes.get(), marker))
            try:
                async with self._write_transaction() as transaction:
                    yield transaction
            finally:
                self._writer_token = None
                _write_scopes.reset(scope)

    @asynccontextmanager
    async def _write_transaction(self) -> AsyncIterator[Transaction]:
        async with self.engine.connect() as connection:
            transaction = Transaction(connection)
            try:
                await self._begin_write(connection)
                yield transaction
                await connection.commit()
            except OperationalError as exc:
                await connection.rollback()
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Storage could not complete the transaction.",
                    503,
                    retryable=True,
                ) from exc
            except BaseException:
                await connection.rollback()
                raise
            if transaction.may_enable_managed_work:
                self.may_have_managed_work = True
            if transaction.may_unblock_runs:
                # A worker woken before commit could scan the old state and go back to sleep.
                self.run_queue_changed.set()
            if transaction.may_unblock_jobs:
                self.job_queue_changed.set()
            if transaction.notification_schedule_changed:
                self.notification_queue_changed.set()
            if transaction.profile_schedule_changed:
                self.profile_queue_changed.set()
            if transaction.has_events:
                self.changed.set()
                notification = self.events_committed
                self.events_committed = asyncio.Event()
                notification.set()

    @staticmethod
    async def _begin_write(connection: AsyncConnection) -> None:
        # Nothing has executed before BEGIN succeeds. Never retry a mutation body or commit.
        for attempt in range(3):
            try:
                await connection.exec_driver_sql("BEGIN IMMEDIATE")
                return
            except OperationalError as error:
                code = getattr(error.orig, "sqlite_errorcode", 0)
                if not isinstance(code, int) or code & 255 != sqlite3.SQLITE_BUSY or attempt == 2:
                    raise
                await connection.rollback()
                await asyncio.sleep(0.05 * (2**attempt))

    async def mutate(
        self,
        method: str,
        path: str,
        key: str | None,
        request: dict[str, JsonValue],
        handler: Mutation,
        *,
        semantic_headers: dict[str, str] | None = None,
        prepare: Preparation | None = None,
        expected_database_epoch: str | None = None,
        response_projection: ResponseProjection | None = None,
    ) -> MutationResult:
        if key is None or not key.strip() or len(key) > 200:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "A valid Idempotency-Key is required.")
        method = method.upper()
        path = path.rstrip("/")
        request_hash = request_fingerprint(request, semantic_headers)
        identity = (
            (tables.idempotency.c.method == method)
            & (tables.idempotency.c.normalized_path == path)
            & (tables.idempotency.c.key == key)
        )
        if prepare is not None:
            async with self.engine.connect() as connection:
                await _require_epoch(connection, expected_database_epoch)
                cached = _saved_response(
                    (await connection.execute(_SAVED_MUTATION.where(identity)))
                    .mappings()
                    .one_or_none(),
                    request_hash,
                )
                if cached is not None:
                    return _decode_response(cached)
            # Preparation is read-only and must never perform an external side effect.
            await prepare()
        async with self.transaction() as transaction:
            await _require_epoch(transaction.connection, expected_database_epoch)
            encoded = _saved_response(
                (await transaction.connection.execute(_SAVED_MUTATION.where(identity)))
                .mappings()
                .one_or_none(),
                request_hash,
            )
            if encoded is None:
                from zeekagent.modules.storage.internal.persistence.resource_visibility import (
                    guard_mutation,
                )

                await guard_mutation(transaction.connection, method, path, request)
                result = await handler(transaction)
                save = insert(tables.idempotency).values(
                    method=method,
                    normalized_path=path,
                    key=key,
                    request_hash=request_hash,
                    created_at=utc_now().isoformat(),
                )
                projection = response_projection(result) if response_projection else None
                if projection is None:
                    await transaction.connection.execute(
                        save.values(response_json=result.model_dump(mode="json"))
                    )
                    return result
                # Capture the exact stored bytes in the same transaction. Hydrate them only
                # after commit so a large historical receipt cannot hold up another writer.
                encoded = (
                    await transaction.connection.execute(
                        save.values(response_json=projection).returning(_RESPONSE_TEXT)
                    )
                ).scalar_one()
        return _decode_response(encoded)

    async def replay(
        self,
        method: str,
        path: str,
        key: str,
        request: dict[str, JsonValue],
        *,
        semantic_headers: dict[str, str] | None = None,
    ) -> MutationResult | None:
        if not key.strip() or len(key) > 200:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "A valid Idempotency-Key is required.")
        async with self.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        _SAVED_MUTATION.where(
                            tables.idempotency.c.method == method.upper(),
                            tables.idempotency.c.normalized_path == path.rstrip("/"),
                            tables.idempotency.c.key == key,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            encoded = _saved_response(row, request_fingerprint(request, semantic_headers))
            return _decode_response(encoded) if encoded is not None else None
