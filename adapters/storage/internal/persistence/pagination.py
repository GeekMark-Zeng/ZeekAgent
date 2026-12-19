"""Opaque cursors over immutable, expiring list snapshots."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from pydantic import JsonValue
from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import tables as tables
from zeekagent.adapters.storage.internal.persistence.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.adapters.storage.internal.persistence.message_pages import MessageSnapshot
from zeekagent.adapters.storage.internal.persistence.resource_scope import require_session
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now

SnapshotReader = Callable[[Transaction], Awaitable[list[dict[str, JsonValue]]]]


def cursor_namespace(query: dict[str, JsonValue]) -> str:
    # Full-payload and version-pinned message snapshots share a cursor format.
    return "message_history" if query.get("resource") == "messages" else "inventory"


def check_limit(limit: int) -> None:
    if not 1 <= limit <= 200:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "The page limit must be between 1 and 200.")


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
        reader: SnapshotReader | MessageSnapshot,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
        visible_session: str | None = None,
    ) -> SnapshotPage:
        if cursor is not None or snapshot_cursor is not None:
            check_limit(limit)
            async with self.database.engine.connect() as connection:
                # Visibility, ownership, expiry and the frozen rows share one read view.
                await connection.exec_driver_sql("BEGIN")
                if isinstance(reader, MessageSnapshot):
                    await require_session(connection, reader.session_id)
                elif visible_session is not None:
                    await require_session(connection, visible_session)
                return await self._read_page(connection, query, reader, cursor, snapshot_cursor)
        async with self.database.transaction() as transaction:
            if visible_session is not None:
                await require_session(transaction.connection, visible_session)
            return await self.page_in_transaction(transaction, query, reader, limit=limit)

    async def page_in_transaction(
        self,
        transaction: Transaction,
        query: dict[str, JsonValue],
        reader: SnapshotReader | MessageSnapshot,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> SnapshotPage:
        check_limit(limit)
        connection = transaction.connection
        if isinstance(reader, MessageSnapshot):
            await require_session(connection, reader.session_id)
        if cursor is not None or snapshot_cursor is not None:
            return await self._read_page(connection, query, reader, cursor, snapshot_cursor)
        expired = select(tables.list_snapshots.c.id).where(
            tables.list_snapshots.c.expires_at <= self.clock().isoformat()
        )
        if await connection.scalar(expired.limit(1)) is not None:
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
        snapshot_id = new_id("list")
        expires_at = self.clock() + timedelta(seconds=self.lifetime_seconds)
        await connection.execute(
            insert(tables.list_snapshots).values(
                id=snapshot_id,
                query_digest=sha256_hex(query),
                page_size=limit,
                expires_at=expires_at.isoformat(),
            )
        )
        if isinstance(reader, MessageSnapshot):
            await reader.capture(connection, snapshot_id)
            return await self._read_page(connection, query, reader, None, snapshot_id)

        from zeekagent.adapters.storage.internal.persistence.resource_visibility import filter_items

        items = await filter_items(
            connection,
            await reader(transaction),
            deleted=query.get("deleted") is True,
            resource=query.get("resource"),
        )
        if items:
            await connection.execute(
                insert(tables.list_snapshot_items),
                [
                    {"snapshot_id": snapshot_id, "ordinal": index, "payload_json": item}
                    for index, item in enumerate(items)
                ],
            )
        if expires_at <= self.clock():
            raise ServiceError(ErrorCode.SNAPSHOT_EXPIRED, "The list snapshot expired.", 410)
        # These are the exact authorized rows just persisted. Avoid a second SQL
        # read and JSON decode of the first page while holding the writer.
        return await self._result(connection, items, snapshot_id, 0, limit, cursor_namespace(query))

    async def _read_page(
        self,
        connection: AsyncConnection,
        query: dict[str, JsonValue],
        reader: SnapshotReader | MessageSnapshot,
        cursor: str | None,
        snapshot_id: str | None,
    ) -> SnapshotPage:
        offset = 0
        namespace = cursor_namespace(query)
        positions = None
        if cursor is not None:
            if cursor.startswith("list_"):
                positions = await DirectoryCursor.for_query(connection, namespace, None)
                try:
                    identity, start = positions.after(cursor).rsplit(":", 1)
                    offset = int(start)
                except (ServiceError, ValueError) as exc:
                    raise ServiceError(
                        ErrorCode.SNAPSHOT_EXPIRED, "The list cursor expired.", 410
                    ) from exc
            else:
                # Earlier versions stored opaque continuation tokens in the database.
                record = (
                    await connection.execute(
                        select(
                            tables.page_cursors.c.snapshot_id, tables.page_cursors.c.offset
                        ).where(tables.page_cursors.c.token == cursor)
                    )
                ).one_or_none()
                if record is None:
                    raise ServiceError(ErrorCode.SNAPSHOT_EXPIRED, "The list cursor expired.", 410)
                identity, offset = record
            if snapshot_id is not None and identity != snapshot_id:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The cursor belongs to another snapshot."
                )
            snapshot_id = identity
        snapshot = (
            (
                await connection.execute(
                    select(tables.list_snapshots).where(tables.list_snapshots.c.id == snapshot_id)
                )
            )
            .mappings()
            .one_or_none()
        )
        if (
            snapshot_id is None
            or snapshot is None
            or datetime.fromisoformat(snapshot["expires_at"]) <= self.clock()
        ):
            raise ServiceError(ErrorCode.SNAPSHOT_EXPIRED, "The list snapshot expired.", 410)
        if snapshot["query_digest"] != sha256_hex(query):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "List filters cannot change within a snapshot."
            )
        page_size = int(snapshot["page_size"])
        if isinstance(reader, MessageSnapshot):
            rows = await reader.read(connection, snapshot_id, offset, page_size + 1)
        else:
            rows = list(
                await connection.scalars(
                    select(tables.list_snapshot_items.c.payload_json)
                    .where(
                        tables.list_snapshot_items.c.snapshot_id == snapshot_id,
                        tables.list_snapshot_items.c.ordinal >= offset,
                    )
                    .order_by(tables.list_snapshot_items.c.ordinal)
                    .limit(page_size + 1)
                )
            )
        return await self._result(
            connection, rows, snapshot_id, offset, page_size, namespace, positions
        )

    @staticmethod
    async def _result(
        connection: AsyncConnection,
        rows: list[dict[str, JsonValue]],
        snapshot_id: str,
        offset: int,
        page_size: int,
        namespace: str,
        positions: DirectoryCursor | None = None,
    ) -> SnapshotPage:
        next_cursor = None
        if len(rows) > page_size:
            positions = positions or await DirectoryCursor.for_query(connection, namespace, None)
            next_cursor = positions.encode(f"{snapshot_id}:{offset + page_size}")
        return SnapshotPage(
            items=rows[:page_size],
            next_cursor=next_cursor,
            snapshot_cursor=snapshot_id,
        )
