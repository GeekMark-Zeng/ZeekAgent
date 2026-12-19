"""Execute a buffered SQLAlchemy statement in one turn on its owning SQLite thread."""

import sqlite3
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any, Self

import aiosqlite
from aiosqlite.context import contextmanager
from sqlalchemy import event
from sqlalchemy.engine import Engine, ExecutionContext

from zeekagent.adapters.storage.internal.persistence.sqlite_connection import (
    TransactionClosingConnection,
)


class _BufferedSQL(str):
    """Only the engine can opt an individual statement into full consumption."""


def install_buffering(engine: Engine) -> None:
    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def mark_buffered(
        connection: object,
        cursor: object,
        statement: str,
        parameters: Any,
        context: ExecutionContext | None,
        executemany: bool,
    ) -> tuple[str, Any]:
        # Connection setup, raw driver calls, streams and unfamiliar adapters keep
        # the normal incremental cursor. No buffering mode is stored on a connection.
        if (
            context is not None
            and getattr(cursor, "server_side", None) is False
            and not context.execution_options.get("stream_results")
        ):
            return _BufferedSQL(statement), parameters
        return statement, parameters


class _Statement(sqlite3.Cursor):
    buffered: list[Any] | None = None

    def execute(self, sql: str, parameters: Any = (), /) -> Self:
        if not isinstance(sql, _BufferedSQL):
            return super().execute(sql, parameters)
        try:
            super().execute(sql, parameters)
            self.buffered = self.fetchall() if self.description else []
            return self
        finally:
            self.close()

    def executemany(self, sql: str, parameters: Iterable[Any], /) -> Self:
        if not isinstance(sql, _BufferedSQL):
            return super().executemany(sql, parameters)
        try:
            super().executemany(sql, parameters)
            self.buffered = []
            return self
        finally:
            self.close()


class _ResultCursor(aiosqlite.Cursor):
    def __init__(self, driver: aiosqlite.Connection, statement: _Statement) -> None:
        super().__init__(driver, statement)
        self.statement = statement

    async def fetchall(self) -> Iterable[sqlite3.Row]:
        if self.statement.buffered is None:
            return await super().fetchall()
        rows, self.statement.buffered = self.statement.buffered, []
        return rows

    async def close(self) -> None:
        if self.statement.buffered is None:
            await super().close()


class BusinessDriver(aiosqlite.Connection):
    """Only the pooled SQLAlchemy driver uses statement-local result buffers."""

    def __init__(self, path: Path, timeout: float) -> None:
        def open_database() -> TransactionClosingConnection:
            return sqlite3.connect(
                path, factory=TransactionClosingConnection, timeout=timeout, check_same_thread=False
            )

        super().__init__(open_database, iter_chunk_size=64)
        self._handle: sqlite3.Connection | None = None
        self._submitted = self._settled = 0

    async def _execute(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        # A cancelled await does not cancel its SQLite worker call. Only a completed
        # turn on that same FIFO proves all earlier statements have returned.
        self._submitted += 1
        turn = self._submitted
        submit: Callable[..., Awaitable[Any]] = super()._execute
        result = await submit(fn, *args, **kwargs)
        self._settled = turn
        return result

    async def rollback(self) -> None:
        # SQLAlchemy also resets a connection after pure reads or an explicit commit.
        # Skip only a definite no-op, never a queued write or an actual transaction.
        if (
            self._handle is not None
            and self._submitted == self._settled
            and not self.in_transaction
        ):
            return
        await super().rollback()

    @contextmanager
    async def cursor(self) -> aiosqlite.Cursor:
        if self._handle is None:
            # Bootstrap through the driver's public cursor API. The connection
            # factory never captures the driver or depends on its private state.
            cursor = await super().cursor()
            self._handle = cursor.connection
            return cursor
        # Allocating the empty cursor performs no SQL. execute/executemany still
        # run through aiosqlite, ordered with rollback, cancellation and close.
        return _ResultCursor(self, self._handle.cursor(factory=_Statement))
