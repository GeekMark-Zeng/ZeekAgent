"""Background cleanup failures identify corruption without publishing private SQL data."""

import asyncio
import sqlite3

import pytest
from sqlalchemy.exc import DatabaseError

from tests.api.test_events import app as app
from zeekagent.modules.service.internal.runtime.job_dispatcher import JobDispatcher, JobHandler


@pytest.mark.parametrize(
    "sqlite_code,diagnostic_code,instruction",
    [
        (sqlite3.SQLITE_CORRUPT, "database_corrupt", "repair"),
        (sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY, "database_reference_conflict", "inspect"),
    ],
)
async def test_database_failure_preserves_a_safe_actionable_job_diagnostic(
    app, sqlite_code, diagnostic_code, instruction
):
    jobs = app.state.jobs
    accepted = await jobs.enqueue(
        "session_delete", "/internal/cleanup", "cleanup", {}, {}, recovery_policy="restart"
    )

    async def corrupt(lease):
        error = sqlite3.DatabaseError("database disk image is malformed: private data")
        error.sqlite_errorcode = sqlite_code
        raise DatabaseError("private SQL", {"secret": "private value"}, error)

    dispatcher = JobDispatcher(jobs, {"session_delete": JobHandler(corrupt)})
    await dispatcher.start()
    try:
        async with asyncio.timeout(5):
            while True:
                changed = jobs.database.events_committed
                job = await jobs.get(accepted.body["job_id"])
                if job.status == "failed":
                    break
                await changed.wait()
        assert job.diagnostics[0].code == diagnostic_code
        assert instruction in job.diagnostics[0].message.lower()
        assert "private" not in job.model_dump_json()
    finally:
        await dispatcher.stop()
