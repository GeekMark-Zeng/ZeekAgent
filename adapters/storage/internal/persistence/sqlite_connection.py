"""Release service-owned SQLite readers and transactions before returning the directory lock."""

import sqlite3
from collections.abc import Callable, Iterable
from typing import Any, overload
from weakref import WeakSet


class TransactionClosingConnection(sqlite3.Connection):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cursors: WeakSet[sqlite3.Cursor] = WeakSet()

    @overload
    def cursor(self, factory: None = None) -> sqlite3.Cursor: ...

    @overload
    def cursor[T: sqlite3.Cursor](self, factory: Callable[[sqlite3.Connection], T]) -> T: ...

    def cursor(
        self, factory: Callable[[sqlite3.Connection], sqlite3.Cursor] | None = None
    ) -> sqlite3.Cursor:
        cursor = super().cursor(factory) if factory is not None else super().cursor()
        self._cursors.add(cursor)
        return cursor

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql: str, parameters: Iterable[Any], /) -> sqlite3.Cursor:
        return self.cursor().executemany(sql, parameters)

    def executescript(self, sql_script: str, /) -> sqlite3.Cursor:
        return self.cursor().executescript(sql_script)

    def close(self) -> None:
        try:
            active = self.in_transaction
        except sqlite3.ProgrammingError:
            # sqlite3.Connection.close remains idempotent after an earlier close.
            super().close()
            return
        try:
            # A cursor retained by a cancelled call can keep the WAL open after sqlite3_close_v2.
            for cursor in list(self._cursors):
                cursor.close()
        finally:
            try:
                if active:
                    self.rollback()
            finally:
                super().close()
