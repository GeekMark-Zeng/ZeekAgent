"""Classify storage failures without exposing SQL statements, parameters or private content."""

import sqlite3

from sqlalchemy.exc import DBAPIError

from zeekagent.domain.models import Diagnostic


def storage_failure_diagnostic(error: Exception) -> Diagnostic | None:
    cause = error.orig if isinstance(error, DBAPIError) else error
    code = getattr(cause, "sqlite_errorcode", None)
    if code == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY:
        return Diagnostic(
            code="database_reference_conflict",
            message="Database reference validation failed. Inspect the job before retrying.",
            severity="error",
            details={"sqlite_errorcode": code},
        )
    if isinstance(code, int) and (code & 0xFF) in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
        return Diagnostic(
            code="database_corrupt",
            message=(
                "The local database is damaged. Back up and repair the data directory "
                "before continuing cleanup."
            ),
            severity="error",
            details={"sqlite_errorcode": code},
        )
    return None
