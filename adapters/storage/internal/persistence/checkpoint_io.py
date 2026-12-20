"""Version-gated native SQLite saver I/O with lossless payload indirection.

Keep LangGraph configuration, metadata, write indices and parent chains intact.
ManagedSqliteSaver owns the writer lock, fencing and cancellation settlement.
"""

import asyncio
import json
import sqlite3
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Any, cast

import aiosqlite
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    DeltaChannelHistory,
    get_checkpoint_id,
    get_checkpoint_metadata,
)
from langgraph.checkpoint.serde.base import SerializerProtocol
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.checkpoint.sqlite.utils import search_where

from zeekagent.adapters.storage.internal.persistence.checkpoint_payloads import (
    collection_statements,
    load_payload,
    schema_statements,
    store_payload,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_retention import (
    SUPPORTED_SQLITE_SAVER,
)
from zeekagent.ports.api.cleanup import complete_cleanup


class PayloadSqliteSaver(AsyncSqliteSaver):
    def __init__(
        self,
        conn: aiosqlite.Connection,
        *,
        serde: SerializerProtocol | None = None,
        listing_reader: aiosqlite.Connection | None = None,
    ):
        super().__init__(conn, serde=serde)
        # A streaming consumer can stop at any yield. The service provides a separate
        # read-only WAL connection so the writer never waits for that consumer.
        self._listing = (
            (listing_reader, asyncio.Lock())
            if listing_reader is not None and listing_reader is not conn
            else (conn, self.lock)
        )

    async def setup(self) -> None:
        if getattr(self, "_payloads_ready", False):
            return
        if version("langgraph-checkpoint-sqlite") != SUPPORTED_SQLITE_SAVER:
            raise RuntimeError(
                "Checkpoint payload storage requires the validated SQLite saver version."
            )
        await super().setup()
        async with self.lock:
            if getattr(self, "_payloads_ready", False):
                return
            await self.conn.execute("PRAGMA recursive_triggers=ON")
            for statement in schema_statements():
                await self.conn.execute(statement)
            await self.conn.commit()
            self._payloads_ready = True

    @asynccontextmanager
    async def _snapshot(self, *, listing: bool = False) -> AsyncIterator[aiosqlite.Connection]:
        await self.setup()
        reader, lock = self._listing if listing else (self.conn, self.lock)
        async with lock:
            try:
                await reader.execute("BEGIN")
                yield reader
            finally:
                await complete_cleanup(reader.rollback())

    async def _load_tuple(
        self, reader: aiosqlite.Connection, row: Sequence[Any]
    ) -> CheckpointTuple:
        thread, namespace, identifier, parent, kind, blob, metadata = row
        key = (thread, namespace, identifier)
        checkpoint = self.serde.loads_typed(await load_payload(reader, kind, blob))
        async with reader.execute(
            "SELECT task_id, channel, type, value FROM writes "
            "WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ? "
            "ORDER BY task_path, task_id, idx",
            key,
        ) as cursor:
            rows = await cursor.fetchall()
        writes = [
            (task, channel, self.serde.loads_typed(await load_payload(reader, tag, value)))
            for task, channel, tag, value in rows
        ]
        return CheckpointTuple(
            {
                "configurable": {
                    "thread_id": thread,
                    "checkpoint_ns": namespace,
                    "checkpoint_id": identifier,
                }
            },
            checkpoint,
            cast(CheckpointMetadata, json.loads(metadata) if metadata is not None else {}),
            {
                "configurable": {
                    "thread_id": thread,
                    "checkpoint_ns": namespace,
                    "checkpoint_id": parent,
                }
            }
            if parent
            else None,
            writes,
        )

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        values = config["configurable"]
        params = [str(values["thread_id"]), values.get("checkpoint_ns", "")]
        query = (
            "SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
            "type, checkpoint, metadata FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ?"
        )
        identifier = get_checkpoint_id(config)
        if identifier:
            query += " AND checkpoint_id = ?"
            params.append(identifier)
        else:
            query += " ORDER BY checkpoint_id DESC LIMIT 1"
        async with self._snapshot() as reader:
            async with reader.execute(query, params) as cursor:
                row = await cursor.fetchone()
            if row is None:
                return None
            saved = await self._load_tuple(reader, row)
            return saved._replace(config=config) if identifier else saved

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        where, params = search_where(config, filter, before)
        query = (
            "SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
            f"type, checkpoint, metadata FROM checkpoints {where} ORDER BY checkpoint_id DESC"
        )
        if limit is not None:
            query += " LIMIT ?"
            params = (*params, limit)
        async with self._snapshot(listing=True) as reader, reader.execute(query, params) as cursor:
            async for row in cursor:
                yield await self._load_tuple(reader, row)

    async def namespace_heads(self, thread_id: str) -> AsyncGenerator[CheckpointTuple, None]:
        """Select the latest IDs through the native key before reading any payloads."""
        query = (
            "WITH heads AS (SELECT thread_id, checkpoint_ns, MAX(checkpoint_id) AS checkpoint_id "
            "FROM checkpoints WHERE thread_id = ? GROUP BY thread_id, checkpoint_ns) "
            "SELECT c.thread_id, c.checkpoint_ns, c.checkpoint_id, c.parent_checkpoint_id, "
            "c.type, c.checkpoint, c.metadata FROM heads JOIN checkpoints AS c "
            "USING (thread_id, checkpoint_ns, checkpoint_id) ORDER BY c.checkpoint_id DESC"
        )
        async with (
            self._snapshot(listing=True) as reader,
            reader.execute(query, (thread_id,)) as cursor,
        ):
            async for row in cursor:
                yield await self._load_tuple(reader, row)

    def _put_payload(
        self,
        db: sqlite3.Connection,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
    ) -> RunnableConfig:
        values = config["configurable"]
        kind, blob = store_payload(db, self.serde.dumps_typed(checkpoint))
        db.execute(
            "INSERT INTO checkpoints (thread_id, checkpoint_ns, checkpoint_id, "
            "parent_checkpoint_id, type, checkpoint, metadata) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id) DO UPDATE SET "
            "parent_checkpoint_id = excluded.parent_checkpoint_id, type = excluded.type, "
            "checkpoint = excluded.checkpoint, metadata = excluded.metadata",
            (
                str(values["thread_id"]),
                values["checkpoint_ns"],
                checkpoint["id"],
                values.get("checkpoint_id"),
                kind,
                blob,
                json.dumps(get_checkpoint_metadata(config, metadata), ensure_ascii=False).encode(
                    "utf-8", "ignore"
                ),
            ),
        ).close()
        return {
            "configurable": {
                "thread_id": values["thread_id"],
                "checkpoint_ns": values["checkpoint_ns"],
                "checkpoint_id": checkpoint["id"],
            }
        }

    def _write_payloads(
        self,
        db: sqlite3.Connection,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str,
    ) -> None:
        values = config["configurable"]
        query = (
            "INSERT INTO writes (thread_id, checkpoint_ns, checkpoint_id, task_id, "
            "idx, channel, type, value, task_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id, task_id, idx) "
        )
        query += (
            "DO UPDATE SET channel = excluded.channel, type = excluded.type, "
            "value = excluded.value, task_path = excluded.task_path"
            if all(channel in WRITES_IDX_MAP for channel, _ in writes)
            else "DO NOTHING"
        )
        parameters = []
        for index, (channel, value) in enumerate(writes):
            kind, blob = store_payload(db, self.serde.dumps_typed(value))
            parameters.append(
                (
                    str(values["thread_id"]),
                    str(values["checkpoint_ns"]),
                    str(values["checkpoint_id"]),
                    task_id,
                    WRITES_IDX_MAP.get(channel, index),
                    channel,
                    kind,
                    blob,
                    task_path,
                ),
            )
        db.executemany(query, parameters).close()

    def _delete_payload_thread(self, db: sqlite3.Connection, thread_id: str) -> None:
        db.execute("DELETE FROM checkpoints WHERE thread_id = ?", (str(thread_id),)).close()
        db.execute("DELETE FROM writes WHERE thread_id = ?", (str(thread_id),)).close()
        for statement in collection_statements():
            db.execute(statement).close()

    async def aget_delta_channel_history(
        self, *, config: RunnableConfig, channels: Sequence[str]
    ) -> Mapping[str, DeltaChannelHistory]:
        # Use the public parent-chain implementation so every payload is hydrated.
        return await BaseCheckpointSaver.aget_delta_channel_history(
            self, config=config, channels=channels
        )
