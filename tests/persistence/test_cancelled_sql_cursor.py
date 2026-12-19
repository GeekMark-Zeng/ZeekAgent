"""A cancelled SQLite statement must not retain a write lock through its traceback."""

import asyncio

import aiosqlite
import pytest
from sqlalchemy import insert, select

from zeekagent.adapters.storage.internal.persistence import tables as tables
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings


async def test_cancelled_statement_releases_writer_while_exception_is_retained(
    tmp_path, monkeypatch
):
    connections = Connections(AppSettings(data_dir=tmp_path, sqlite_busy_timeout_ms=20))
    await connections.open()
    database = connections.business
    entered = asyncio.Event()
    original = aiosqlite.Cursor.execute

    async def delayed(cursor, sql, parameters=None):
        result = await original(cursor, sql, parameters)
        if sql.startswith("SELECT ") and "FROM zeek_service_meta" in sql:
            entered.set()
            await asyncio.Event().wait()
        return result

    monkeypatch.setattr(aiosqlite.Cursor, "execute", delayed)

    async def cancelled_write():
        async with database.transaction() as transaction:
            await transaction.connection.execute(
                insert(tables.service_meta).values(key="cancelled", value_json="discard")
            )
            await transaction.connection.execute(select(tables.service_meta.c.key))

    task = asyncio.create_task(cancelled_write())
    try:
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError) as interrupted:
            await task
        monkeypatch.setattr(aiosqlite.Cursor, "execute", original)
        # Retain the exception as the runtime does for checkpoint error reporting.
        assert interrupted.value.__traceback__ is not None
        async with database.transaction() as transaction:
            await transaction.connection.execute(
                insert(tables.service_meta).values(key="next", value_json="committed")
            )
        async with database.engine.connect() as connection:
            values = dict(
                (
                    await connection.execute(
                        select(tables.service_meta.c.key, tables.service_meta.c.value_json)
                    )
                ).all()
            )
        assert "cancelled" not in values
        assert values["next"] == "committed"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await connections.close()
