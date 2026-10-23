"""Release SQLite transactions before deferred connection destruction."""

import sqlite3


class TransactionClosingConnection(sqlite3.Connection):
    def close(self) -> None:
        # A cancelled SQLAlchemy call can retain a cursor in its exception traceback.
        # sqlite3_close_v2 then defers destruction, including the implicit rollback.
        # Roll back on the SQLite worker thread before closing, without replaying SQL.
        try:
            active = self.in_transaction
        except sqlite3.ProgrammingError:
            # sqlite3.Connection.close remains idempotent after an earlier close.
            super().close()
            return
        try:
            if active:
                self.rollback()
        finally:
            super().close()
