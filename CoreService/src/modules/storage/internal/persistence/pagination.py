"""Opaque cursors over immutable, expiring list snapshots."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from pydantic import JsonValue
from sqlalchemy import delete, insert, select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now
from zeekagent.modules.storage.internal.persistence import tables as tables
from zeekagent.modules.storage.internal.persistence.transactions import Database, Transaction

SnapshotReader = Callable[[Transaction], Awaitable[list[dict[str, JsonValue]]]]


class Paginator:
    def __init__(
        self,
        database: Database,
        lifetime_seconds: int = 900,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        if lifetime_seconds < 1:
            raise ValueError("Snapshot lifetime must be positive.")
        self.database = database
        self.lifetime_seconds = lifetime_seconds
        self.clock = clock

    async def page(
        self,
        query: dict[str, JsonValue],
        reader: SnapshotReader,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> SnapshotPage:
        async with self.database.transaction() as transaction:
            return await self.page_in_transaction(
                transaction,
                query,
                reader,
                limit=limit,
                cursor=cursor,
                snapshot_cursor=snapshot_cursor,
            )

    async def page_in_transaction(
        self,
        transaction: Transaction,
        query: dict[str, JsonValue],
        reader: SnapshotReader,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> SnapshotPage:
        if not 1 <= limit <= 200:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The page limit must be between 1 and 200."
            )
        digest = sha256_hex(query)
        connection = transaction.connection
        expired = select(tables.list_snapshots.c.id).where(
            tables.list_snapshots.c.expires_at <= self.clock().isoformat()
        )
        await connection.execute(
            delete(tables.page_cursors).where(tables.page_cursors.c.snapshot_id.in_(expired))
        )
        await connection.execute(
            delete(tables.list_snapshot_items).where(
                tables.list_snapshot_items.c.snapshot_id.in_(expired)
            )
        )
        await connection.execute(
            delete(tables.list_snapshots).where(tables.list_snapshots.c.id.in_(expired))
        )
        offset = 0
        snapshot_id = snapshot_cursor
        if cursor is not None:
            cursor_record = (
                (
                    await connection.execute(
                        select(tables.page_cursors).where(tables.page_cursors.c.token == cursor)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if cursor_record is None:
                raise ServiceError(ErrorCode.SNAPSHOT_EXPIRED, "The list cursor expired.", 410)
            if snapshot_id is not None and cursor_record["snapshot_id"] != snapshot_id:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The cursor belongs to another snapshot."
                )
            snapshot_id = cursor_record["snapshot_id"]
            offset = cursor_record["offset"]
        if snapshot_id is None:
            snapshot_id = new_id("list")
            await connection.execute(
                insert(tables.list_snapshots).values(
                    id=snapshot_id,
                    query_digest=digest,
                    page_size=limit,
                    expires_at=(
                        self.clock() + timedelta(seconds=self.lifetime_seconds)
                    ).isoformat(),
                )
            )
            items = await reader(transaction)
            from zeekagent.modules.storage.internal.persistence.resource_visibility import (
                filter_items,
            )

            items = await filter_items(connection, items, deleted=query.get("deleted") is True)
            if items:
                await connection.execute(
                    insert(tables.list_snapshot_items),
                    [
                        {"snapshot_id": snapshot_id, "ordinal": index, "payload_json": item}
                        for index, item in enumerate(items)
                    ],
                )
        snapshot = (
            (
                await connection.execute(
                    select(tables.list_snapshots).where(tables.list_snapshots.c.id == snapshot_id)
                )
            )
            .mappings()
            .one_or_none()
        )
        if snapshot is None or datetime.fromisoformat(snapshot["expires_at"]) <= self.clock():
            raise ServiceError(ErrorCode.SNAPSHOT_EXPIRED, "The list snapshot expired.", 410)
        if snapshot["query_digest"] != digest:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "List filters cannot change within a snapshot."
            )
        page_size = int(snapshot["page_size"])
        rows = (
            (
                await connection.execute(
                    select(tables.list_snapshot_items.c.payload_json)
                    .where(
                        tables.list_snapshot_items.c.snapshot_id == snapshot_id,
                        tables.list_snapshot_items.c.ordinal >= offset,
                    )
                    .order_by(tables.list_snapshot_items.c.ordinal)
                    .limit(page_size + 1)
                )
            )
            .scalars()
            .all()
        )
        next_cursor = None
        if len(rows) > page_size:
            next_cursor = new_id("page")
            await connection.execute(
                insert(tables.page_cursors).values(
                    token=next_cursor, snapshot_id=snapshot_id, offset=offset + page_size
                )
            )
        return SnapshotPage(
            items=list(rows[:page_size]),
            next_cursor=next_cursor,
            snapshot_cursor=snapshot_id,
        )
