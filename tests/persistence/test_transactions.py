"""Persistent transaction, idempotency, event, and snapshot behavior."""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import tables as tables
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.pagination import Paginator
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
    expected_version,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import utc_now


@pytest.fixture
async def connections(tmp_path: Path) -> AsyncIterator[Connections]:
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        yield connections
    finally:
        await connections.close()


@pytest.fixture
def database(connections: Connections) -> Database:
    assert connections.business is not None
    return connections.business


@pytest.mark.parametrize("owner", ["business", "saver", "store"])
async def test_shutdown_releases_the_database_even_if_a_reader_is_retained(tmp_path, owner):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        statement = "SELECT key FROM zeek_service_meta ORDER BY key"
        if owner == "business":
            async with connections.engine.connect() as connection:
                raw = (await connection.get_raw_connection()).driver_connection
                reader = await raw.execute(statement)
        else:
            native = connections.saver if owner == "saver" else connections.store
            reader = await native.conn.execute(statement)
        assert await reader.fetchone() is not None
        assert (tmp_path / "zeek.db-wal").exists()
    finally:
        await connections.close()
    assert not (tmp_path / "zeek.db-wal").exists()
    (tmp_path / "zeek.db").rename(tmp_path / "closed.db")


async def test_closing_the_store_joins_its_worker_and_preserves_an_admitted_write(
    tmp_path, monkeypatch
):
    settings = AppSettings(data_dir=tmp_path)
    service = Connections(settings)
    before = asyncio.all_tasks()
    await service.open()
    store = service.store
    owned_tasks = asyncio.all_tasks() - before
    entered, release = asyncio.Event(), asyncio.Event()
    batch = store.abatch

    async def hold_batch(ops):
        entered.set()
        await release.wait()
        return await batch(ops)

    monkeypatch.setattr(store, "abatch", hold_batch)
    write = asyncio.create_task(store.aput(("user",), "preference", {"settled": True}))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        closing = asyncio.create_task(service.close())
        second_close = asyncio.create_task(service.close())
        await asyncio.sleep(0)
    finally:
        release.set()
    await asyncio.gather(closing, second_close, write)
    assert owned_tasks and all(task.done() for task in owned_tasks)
    with pytest.raises(RuntimeError, match="Store is closing"):
        await store.aget(("user",), "preference")
    reopened = Connections(settings)
    await reopened.open()
    try:
        saved = await reopened.store.aget(("user",), "preference")
        assert saved.value == {"settled": True}
    finally:
        await reopened.close()


async def create_record(transaction: Transaction) -> MutationResult:
    await transaction.connection.execute(
        insert(tables.service_meta).values(key="sample", value_json={"value": 1})
    )
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            payload={"resource_kind": "service", "resource_id": "sample", "version": 1},
        )
    )
    return MutationResult(status_code=201, body={"id": "sample"}, headers={"ETag": '"1"'})


async def test_concurrent_retries_return_one_committed_resource_and_event(database: Database):
    results = await asyncio.gather(
        *[
            database.mutate("POST", "/resources", "same-key", {"value": 1}, create_record)
            for _ in range(8)
        ]
    )
    assert all(result == results[0] for result in results)
    assert results[0].status_code == 201
    assert results[0].headers == {"ETag": '"1"'}
    async with database.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(tables.events)) == 1
        assert await connection.scalar(select(func.count()).select_from(tables.idempotency)) == 1
        assert await connection.scalar(
            select(tables.service_meta.c.value_json).where(tables.service_meta.c.key == "sample")
        ) == {"value": 1}
    assert database.changed.is_set()


@pytest.mark.parametrize("cancel", [False, True], ids=["commit-failure", "cancel-before-commit"])
async def test_next_writer_sees_a_rolled_back_large_mutation_and_the_original_can_retry(
    database, monkeypatch, cancel
):
    at_commit, release = asyncio.Event(), asyncio.Event()
    original_commit = AsyncConnection.commit
    selected = None

    async def controlled_commit(connection):
        if connection is selected:
            at_commit.set()
            await release.wait()
            raise OperationalError("COMMIT", {}, RuntimeError("Storage write failed"))
        await original_commit(connection)

    async def large(transaction):
        nonlocal selected
        selected = transaction.connection
        await transaction.prepare_bulk_write()
        return await create_record(transaction)

    missing = select(tables.service_meta.c.key).where(tables.service_meta.c.key == "sample")

    async def follow(transaction):
        assert await transaction.connection.scalar(missing) is None
        return MutationResult(status_code=200, body={"observed": "rolled_back"}, headers={})

    monkeypatch.setattr(AsyncConnection, "commit", controlled_commit)
    first = asyncio.create_task(database.mutate("POST", "/resources", "large", {}, large))
    await asyncio.wait_for(at_commit.wait(), 2)
    second = asyncio.create_task(database.mutate("POST", "/resources", "following", {}, follow))
    try:
        async with database.engine.connect() as reader:
            assert await reader.scalar(missing) is None and not second.done()
        if cancel:
            first.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError if cancel else ServiceError):
            await first
        assert (await asyncio.wait_for(second, 2)).body == {"observed": "rolled_back"}
    finally:
        release.set()
        await asyncio.gather(first, second, return_exceptions=True)
    retried = await database.mutate("POST", "/resources", "large", {}, create_record)
    assert retried.status_code == 201
    assert await database.mutate("POST", "/resources", "large", {}, create_record) == retried
    async with database.engine.connect() as reader:
        assert await reader.scalar(select(func.count()).select_from(tables.events)) == 1
        assert await reader.scalar(select(func.count()).select_from(tables.idempotency)) == 2


@pytest.mark.parametrize(
    "cache,threshold",
    [(-1000, 2), (4096, 0), (-4096, 100000)],
    ids=["automatic-checkpoint", "manual-checkpoint", "below-threshold"],
)
async def test_large_commits_restore_pool_policy_and_respect_manual_checkpointing(
    database, cache, threshold
):
    async def settings(connection):
        values = []
        for name in ("main.cache_size", "wal_autocheckpoint", "main.synchronous", "foreign_keys"):
            values.append((await connection.exec_driver_sql("PRAGMA " + name)).scalar_one())
        return tuple(values)

    async with database.engine.connect() as connection:
        await connection.exec_driver_sql(f"PRAGMA main.cache_size={cache}")
        await connection.exec_driver_sql(f"PRAGMA wal_autocheckpoint={threshold}")
        before = await settings(connection)
        await connection.exec_driver_sql("PRAGMA main.wal_checkpoint(TRUNCATE)")
        physical = (await connection.get_raw_connection()).driver_connection
    async with database.transaction() as transaction:
        await transaction.prepare_bulk_write()
        await transaction.prepare_bulk_write()
        during = await settings(transaction.connection)
        assert during == (
            cache if cache > 0 else -8192,
            0 if sqlite3.sqlite_version_info >= (3, 51) else threshold,
            *before[2:],
        )
        await create_record(transaction)
    async with database.engine.connect() as connection:
        assert (await connection.get_raw_connection()).driver_connection is physical
        assert await settings(connection) == before
        if sqlite3.sqlite_version_info >= (3, 51):
            busy, frames, copied = (
                await connection.exec_driver_sql("PRAGMA main.wal_checkpoint(NOOP)")
            ).one()
            assert busy == 0 and frames > 0
            assert copied == (frames if threshold == 2 else 0)
        assert (await connection.exec_driver_sql("PRAGMA foreign_key_check")).all() == []
        assert await connection.scalar(select(func.count()).select_from(tables.events)) == 1


async def test_a_pinned_reader_keeps_its_snapshot_during_a_large_commit(database):
    count = select(func.count()).select_from(tables.events)
    async with database.engine.connect() as reader:
        await reader.exec_driver_sql("BEGIN")
        assert await reader.scalar(count) == 0
        async with database.transaction() as tx:
            await tx.connection.exec_driver_sql("PRAGMA wal_autocheckpoint=1")
            await tx.prepare_bulk_write()
            await create_record(tx)
        assert await reader.scalar(count) == 0
        async with database.engine.connect() as current:
            assert await current.scalar(count) == 1
            busy, frames, copied = (
                await current.exec_driver_sql("PRAGMA main.wal_checkpoint(PASSIVE)")
            ).one()
            assert busy == 0 and frames > copied
        await reader.rollback()
        busy, frames, copied = (
            await reader.exec_driver_sql("PRAGMA main.wal_checkpoint(PASSIVE)")
        ).one()
        assert busy == 0 and frames == copied


async def test_failed_policy_restoration_discards_only_the_connection_after_durable_commit(
    database, monkeypatch
):
    driver_sql = AsyncConnection.exec_driver_sql
    original_physical = None

    async def fail_restore(connection, statement, *args, **kwargs):
        if statement == "PRAGMA main.cache_size=-1111":
            raise OperationalError(statement, {}, RuntimeError("Connection lost during cleanup"))
        return await driver_sql(connection, statement, *args, **kwargs)

    async def save(transaction):
        nonlocal original_physical
        connection = transaction.connection
        original_physical = (await connection.get_raw_connection()).driver_connection
        await driver_sql(connection, "PRAGMA main.cache_size=-1111")
        await transaction.prepare_bulk_write()
        return await create_record(transaction)

    monkeypatch.setattr(AsyncConnection, "exec_driver_sql", fail_restore)
    first = await database.mutate("POST", "/resources", "committed", {}, save)
    assert first.status_code == 201 and database.changed.is_set()
    assert await database.mutate("POST", "/resources", "committed", {}, save) == first
    async with database.engine.connect() as current:
        assert (await current.get_raw_connection()).driver_connection is not original_physical
        assert await current.scalar(select(func.count()).select_from(tables.events)) == 1
        assert (await current.exec_driver_sql("PRAGMA wal_autocheckpoint")).scalar_one() > 0


@pytest.mark.parametrize(
    "headers,body", [({"If-Match": '"2"'}, {"value": 1}), ({"If-Match": '"1"'}, {"value": 2})]
)
async def test_reusing_a_key_with_different_semantics_is_rejected(database, headers, body):
    await database.mutate(
        "POST",
        "/resources",
        "key",
        {"value": 1},
        create_record,
        semantic_headers={"if-match": '"1"'},
    )
    with pytest.raises(ServiceError) as error:
        await database.mutate(
            "POST", "/resources", "key", body, create_record, semantic_headers=headers
        )
    assert error.value.code == ErrorCode.IDEMPOTENCY_CONFLICT
    assert error.value.status_code == 409


async def test_failure_rolls_back_resource_event_and_idempotency_together(database: Database):
    async def failing(transaction: Transaction) -> MutationResult:
        await create_record(transaction)
        raise RuntimeError("Abort the transaction.")

    with pytest.raises(RuntimeError, match="Abort the transaction"):
        await database.mutate("POST", "/resources", "key", {"value": 1}, failing)
    async with database.engine.connect() as connection:
        assert (
            await connection.scalar(
                select(tables.service_meta.c.key).where(tables.service_meta.c.key == "sample")
            )
            is None
        )
        assert await connection.scalar(select(func.count()).select_from(tables.events)) == 0
        assert await connection.scalar(select(func.count()).select_from(tables.idempotency)) == 0
    assert not database.changed.is_set()
    result = await database.mutate("POST", "/resources", "key", {"value": 1}, create_record)
    assert result.body == {"id": "sample"}


async def test_cas_rejects_a_stale_version_without_overwriting_the_new_value(database: Database):
    await database.mutate("POST", "/resources", "key", {"value": 1}, create_record)
    async with database.transaction() as transaction:
        updated = await transaction.update_versioned(
            tables.service_meta, "sample", 1, {"value_json": {"value": 2}}, key_column="key"
        )
        assert updated == 2
    with pytest.raises(ServiceError) as error:
        async with database.transaction() as transaction:
            await transaction.update_versioned(
                tables.service_meta, "sample", 1, {"value_json": {"value": 3}}, key_column="key"
            )
    assert error.value.code == ErrorCode.VERSION_CONFLICT
    assert error.value.details["current_version"] == 2
    async with database.engine.connect() as connection:
        assert await connection.scalar(
            select(tables.service_meta.c.value_json).where(tables.service_meta.c.key == "sample")
        ) == {"value": 2}


@pytest.mark.parametrize("invalid", [None, 3])
async def test_first_event_cannot_publish_without_a_text_epoch(database: Database, invalid):
    async with database.transaction() as tx:
        meta = tables.service_meta
        match = meta.c.key == "event_epoch"
        await tx.connection.execute(
            delete(meta).where(match)
            if invalid is None
            else meta.update().where(match).values(value_json=invalid)
        )
        count = select(func.count()).select_from(tables.events)
        before = await tx.connection.scalar(count)
        with pytest.raises(RuntimeError, match="epoch"):
            await tx.append_event(EventDraft(type="configuration.changed", payload={}))
        assert await tx.connection.scalar(count) == before


async def test_event_sequence_is_not_reused_after_history_deletion(database: Database):
    draft = EventDraft(type="configuration.changed", payload={"resource_kind": "service"})
    async with database.transaction() as transaction:
        first = await transaction.append_event(draft)
    async with database.transaction() as transaction:
        await transaction.connection.execute(delete(tables.events))
    async with database.transaction() as transaction:
        second = await transaction.append_event(draft)
    assert second.sequence > first.sequence
    assert second.event_id != first.event_id


async def read_items(transaction: Transaction):
    rows = await transaction.connection.execute(
        select(tables.service_meta.c.key, tables.service_meta.c.value_json)
        .where(tables.service_meta.c.key.like("item_%"))
        .order_by(tables.service_meta.c.key)
    )
    return [{"id": row.key, "value": row.value_json} for row in rows]


async def seed_items(database: Database):
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(tables.service_meta),
            [{"key": f"item_{index}", "value_json": index} for index in (1, 2, 3)],
        )


async def test_snapshot_pages_survive_changes_to_the_source_collection(database: Database):
    await seed_items(database)
    paginator = Paginator(database)
    first = await paginator.page({"collection": "items"}, read_items, limit=2)
    assert [item["id"] for item in first.items] == ["item_1", "item_2"]
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            delete(tables.service_meta).where(tables.service_meta.c.key == "item_3")
        )
        await transaction.connection.execute(
            insert(tables.service_meta).values(key="item_4", value_json=4)
        )
    second = await paginator.page({"collection": "items"}, read_items, cursor=first.next_cursor)
    assert second.items == [{"id": "item_3", "value": 3}]
    assert second.snapshot_cursor == first.snapshot_cursor
    assert second.next_cursor is None


async def test_existing_inventory_pages_do_not_queue_behind_an_unrelated_write(database: Database):
    await seed_items(database)
    paginator = Paginator(database)
    query = {"collection": "items"}
    first = await paginator.page(query, read_items, limit=1)
    ready = asyncio.Event()

    async def read_snapshot():
        await ready.wait()
        page = await paginator.page(query, read_items, snapshot_cursor=first.snapshot_cursor)
        assert page.items == first.items
        for index in (2, 3):
            assert page.next_cursor
            page = await paginator.page(
                query, read_items, cursor=page.next_cursor, snapshot_cursor=first.snapshot_cursor
            )
            assert page.items == [{"id": f"item_{index}", "value": index}]
        assert page.next_cursor is None

    reader = asyncio.create_task(read_snapshot())
    async with database.transaction() as tx:
        await tx.connection.execute(
            delete(tables.service_meta).where(tables.service_meta.c.key == "item_2")
        )
        ready.set()
        await asyncio.wait_for(reader, 2)


async def test_legacy_page_token_can_continue_across_the_signed_cursor_boundary(database: Database):
    await seed_items(database)
    paginator = Paginator(database)
    query = {"collection": "items"}
    first = await paginator.page(query, read_items, limit=1)
    async with database.transaction() as tx:
        await tx.connection.execute(
            insert(tables.page_cursors).values(
                token="page_legacy", snapshot_id=first.snapshot_cursor, offset=1
            )
        )
    second = await paginator.page(query, read_items, cursor="page_legacy")
    assert second.items == [{"id": "item_2", "value": 2}]
    assert second.next_cursor
    with pytest.raises(ServiceError) as invalid:
        await paginator.page(query, read_items, cursor=second.next_cursor + "bad")
    assert invalid.value.code == ErrorCode.SNAPSHOT_EXPIRED
    last = await paginator.page(query, read_items, cursor=second.next_cursor)
    assert last.items == [{"id": "item_3", "value": 3}] and last.next_cursor is None


async def test_snapshot_cursors_cannot_be_reused_with_different_filters(database: Database):
    await seed_items(database)
    paginator = Paginator(database)
    first = await paginator.page({"collection": "items"}, read_items, limit=2)
    with pytest.raises(ServiceError) as error:
        await paginator.page({"collection": "other"}, read_items, cursor=first.next_cursor)
    assert error.value.code == ErrorCode.INVALID_REQUEST


async def test_expired_snapshots_require_a_new_list_view(database: Database):
    await seed_items(database)
    now = utc_now()
    paginator = Paginator(database, lifetime_seconds=10, clock=lambda: now)
    first = await paginator.page({"collection": "items"}, read_items, limit=2)
    now += timedelta(seconds=11)
    with pytest.raises(ServiceError) as error:
        await paginator.page({"collection": "items"}, read_items, cursor=first.next_cursor)
    assert error.value.code == ErrorCode.SNAPSHOT_EXPIRED
    assert error.value.status_code == 410


@pytest.mark.parametrize("value", ["1", 'W/"1"', '"0"', "*", '"1", "2"'])
def test_version_checks_require_one_strong_resource_etag(value: str):
    with pytest.raises(ServiceError) as error:
        expected_version(value)
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_missing_version_is_distinct_from_a_malformed_version():
    with pytest.raises(ServiceError) as error:
        expected_version(None)
    assert error.value.code == ErrorCode.VERSION_REQUIRED
    assert error.value.status_code == 428
    assert expected_version('"42"') == 42
