"""Persistent transaction, idempotency, event, and snapshot behavior."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, func, insert, select

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.storage.internal.persistence import tables as tables
from zeekagent.modules.storage.internal.persistence.connections import Connections
from zeekagent.modules.storage.internal.persistence.pagination import Paginator
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
    expected_version,
)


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
