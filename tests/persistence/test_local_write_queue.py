"""Local writers wait without consuming SQLite's cross-connection busy timeout."""

import asyncio

import pytest
from sqlalchemy import insert, select

from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError


@pytest.fixture
async def database(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path, sqlite_busy_timeout_ms=10))
    await connections.open()
    try:
        yield connections.business
    finally:
        await connections.close()


async def write(database, key, entered=None):
    if entered:
        entered.set()
    async with database.transaction() as transaction:
        await transaction.connection.execute(insert(service_meta).values(key=key, value_json=key))


async def test_local_writer_waits_past_sqlite_busy_timeout_and_commits(database):
    entered = asyncio.Event()
    async with database.transaction() as transaction:
        await transaction.connection.execute(insert(service_meta).values(key="first", value_json=1))
        # A separate request has its own context, unlike nested writes inside a transaction.
        import contextvars

        second = asyncio.create_task(
            write(database, "second", entered), context=contextvars.Context()
        )
        await entered.wait()
        await asyncio.sleep(0.15)
        finished_early = second.done()
    result = await asyncio.gather(second, return_exceptions=True)
    assert not finished_early, result
    assert result == [None]
    async with database.engine.connect() as connection:
        assert (
            await connection.scalar(
                select(service_meta.c.value_json).where(service_meta.c.key == "second")
            )
            == "second"
        )


async def test_cancelled_queued_writer_does_not_block_the_next_request(database):
    import contextvars

    async with database.transaction():
        entered = asyncio.Event()
        waiting = asyncio.create_task(
            write(database, "cancelled", entered), context=contextvars.Context()
        )
        await entered.wait()
        await asyncio.sleep(0.05)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
    await write(database, "after-cancel")
    async with database.engine.connect() as connection:
        values = list(
            await connection.scalars(
                select(service_meta.c.key).where(
                    service_meta.c.key.in_(["cancelled", "after-cancel"])
                )
            )
        )
    assert values == ["after-cancel"]


@pytest.mark.parametrize("child", [False, True])
async def test_nested_write_is_rejected_without_deadlocking_its_owner(database, child):
    async with database.transaction():
        with pytest.raises(ServiceError, match="Nested write"):
            if child:
                await asyncio.create_task(write(database, "nested"))
            else:
                await write(database, "nested")
    await write(database, "after-nested")
