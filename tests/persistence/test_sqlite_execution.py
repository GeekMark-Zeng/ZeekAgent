"""Result and streaming semantics shared by the business engine and its asynchronous driver."""

import threading

import pytest
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import IntegrityError

from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import database as database
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import Database


async def test_result_metadata_survives_later_statements_and_savepoint_rollback(database: Database):
    rows = [{"key": f"entry-{index}", "value_json": index} for index in range(5)]
    async with database.transaction() as tx:
        connection = tx.connection
        inserted = await connection.execute(insert(service_meta), rows)
        assert inserted.rowcount == len(rows)
        changes = await connection.execute(
            update(service_meta)
            .where(service_meta.c.key.like("entry-%"))
            .values(value_json={"approved": True})
            .returning(service_meta.c.key, service_meta.c.value_json)
        )
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(insert(service_meta).values(rows[0]))
        result = await connection.execute(
            select(service_meta.c.key).where(service_meta.c.key == "not-present")
        )
        assert list(result.keys()) == ["key"]
        assert result.all() == []
        assert dict(changes.tuples().all()) == {row["key"]: {"approved": True} for row in rows}


async def test_streamed_rows_stay_lazy_and_do_not_execute_on_the_service_loop(database: Database):
    threads = []

    def observe(value):
        threads.append(threading.get_ident())
        return value

    loop_thread = threading.get_ident()
    async with database.engine.connect() as connection:
        driver = (await connection.get_raw_connection()).driver_connection
        await driver.create_function("seen_by_stream", 1, observe)
        query = text(
            "WITH RECURSIVE seq(n) AS (SELECT 0 UNION ALL SELECT n + 1 FROM seq WHERE n < 999) "
            "SELECT seen_by_stream(n) FROM seq"
        )
        async with connection.stream(query) as result:
            assert [row[0] for row in await result.fetchmany(2)] == [0, 1]
            assert 2 <= len(threads) < 1000
        threads.clear()
        assert (await connection.execute(query)).scalars().all() == list(range(1000))
        assert len(threads) == 1000
        assert loop_thread not in threads
