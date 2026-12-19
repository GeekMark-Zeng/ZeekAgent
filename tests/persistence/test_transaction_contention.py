"""Retry only acquisition of SQLite's write slot, never an executed mutation."""

import asyncio
import sqlite3

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError

from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import create_record
from tests.persistence.test_transactions import database as database
from zeekagent.adapters.storage.internal.persistence import tables as tables
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError


@pytest.mark.parametrize("release", [False, True])
async def test_short_external_writer_contention_is_bounded_before_any_effect(tmp_path, release):
    connections = Connections(AppSettings(data_dir=tmp_path, sqlite_busy_timeout_ms=10))
    await connections.open()
    database = connections.business
    assert database is not None and connections.engine is not None
    blocker = sqlite3.connect(connections.database)
    blocker.execute("BEGIN IMMEDIATE")
    busy = asyncio.Event()
    observed, effects = [], []

    def report(context):
        if getattr(context.original_exception, "sqlite_errorcode", 0) & 255 == sqlite3.SQLITE_BUSY:
            observed.append(context.statement)
            busy.set()

    event.listen(connections.engine.sync_engine, "handle_error", report)

    async def mutate(transaction):
        effects.append("entered")
        return await create_record(transaction)

    task = asyncio.create_task(database.mutate("POST", "/record", "one", {}, mutate))
    try:
        await asyncio.wait_for(busy.wait(), 2)
        if release:
            blocker.rollback()
            result = await asyncio.wait_for(task, 2)
            assert result.body == {"id": "sample"}
            assert effects == ["entered"]
            async with database.engine.connect() as connection:
                assert await connection.scalar(select(func.count()).select_from(tables.events)) == 1
        else:
            with pytest.raises(ServiceError) as failure:
                await asyncio.wait_for(task, 2)
            assert failure.value.status_code == 503 and failure.value.retryable
            assert effects == []
        assert 1 <= len(observed) <= 3
        assert set(observed) == {"BEGIN IMMEDIATE"}
    finally:
        blocker.rollback()
        blocker.close()
        await asyncio.gather(task, return_exceptions=True)
        await connections.close()


async def test_busy_failure_after_a_mutation_started_is_never_replayed(database):
    effects = []

    async def mutate(transaction):
        effects.append("entered")
        await create_record(transaction)
        error = sqlite3.OperationalError("database is locked")
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        raise OperationalError("INSERT", {}, error)

    with pytest.raises(ServiceError):
        await database.mutate("POST", "/record", "one", {}, mutate)
    assert effects == ["entered"]
    async with database.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(tables.events)) == 0
        assert await connection.scalar(select(func.count()).select_from(tables.idempotency)) == 0
