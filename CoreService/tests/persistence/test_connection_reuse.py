"""Reuse bounded database connections without carrying uncommitted state across borrowers."""

import asyncio

import pytest
from sqlalchemy import event, insert, select, text

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.storage.internal.persistence.connections import Connections
from zeekagent.modules.storage.internal.persistence.tables import service_meta


async def test_short_reads_reuse_database_connections_and_restore_foreign_keys(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    opened = 0

    def connected(*_):
        nonlocal opened
        opened += 1

    event.listen(connections.engine.sync_engine, "connect", connected)
    try:
        for _ in range(100):
            async with connections.engine.connect() as connection:
                assert await connection.scalar(text("PRAGMA foreign_keys")) == 1
                assert await connection.scalar(text("SELECT 1")) == 1
        assert opened <= 1
    finally:
        await connections.close()


async def test_cancelled_pool_wait_does_not_consume_a_slot_or_modify_data(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    held = []
    entered = asyncio.Event()

    async def waiting():
        entered.set()
        async with connections.engine.connect() as connection:
            await connection.execute(insert(service_meta).values(key="unexpected", value_json=1))
            await connection.commit()

    try:
        for _ in range(16):
            held.append(await connections.engine.connect())
        task = asyncio.create_task(waiting())
        await entered.wait()
        await asyncio.sleep(0.05)
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await held.pop().close()
        async with asyncio.timeout(1):
            async with connections.engine.connect() as connection:
                assert (
                    await connection.scalar(
                        select(service_meta.c.key).where(service_meta.c.key == "unexpected")
                    )
                    is None
                )
    finally:
        for connection in held:
            await connection.close()
        await connections.close()


async def test_returning_a_connection_rolls_back_uncommitted_work(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        async with connections.engine.connect() as connection:
            await connection.execute(insert(service_meta).values(key="uncommitted", value_json=1))
        async with connections.engine.connect() as connection:
            assert (
                await connection.scalar(
                    select(service_meta.c.key).where(service_meta.c.key == "uncommitted")
                )
                is None
            )
        async with connections.business.transaction() as transaction:
            await transaction.connection.execute(
                insert(service_meta).values(key="committed", value_json=2)
            )
        async with connections.engine.connect() as connection:
            assert (
                await connection.scalar(
                    select(service_meta.c.value_json).where(service_meta.c.key == "committed")
                )
                == 2
            )
    finally:
        await connections.close()


async def test_exhausted_pool_reports_capacity_without_replaying_a_mutation(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    held = []
    try:
        for _ in range(16):
            held.append(await connections.engine.connect())
        with pytest.raises(ServiceError) as error:
            async with connections.business.transaction() as transaction:
                await transaction.connection.execute(
                    insert(service_meta).values(key="must-not-run", value_json=1)
                )
        assert error.value.code == ErrorCode.CAPACITY_EXCEEDED
        assert error.value.status_code == 503
        assert error.value.details == {"resource": "database_connections"}
        await held.pop().close()
        async with connections.engine.connect() as connection:
            assert (
                await connection.scalar(
                    select(service_meta.c.key).where(service_meta.c.key == "must-not-run")
                )
                is None
            )
    finally:
        for connection in held:
            await connection.close()
        await connections.close()
