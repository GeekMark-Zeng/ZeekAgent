"""Own native semantic-index connections while preserving journaled publication."""

import json
from array import array
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from langgraph.store.base import BaseStore
from langgraph.store.sqlite import AsyncSqliteStore

from zeekagent.adapters.storage.internal.application.semantic_writes import (
    SemanticWriteJournal,
    intent_key,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database


@dataclass(frozen=True)
class SemanticIndexEntry:
    value: dict[str, Any]
    score: float | None = None


class SemanticIndexSession:
    def __init__(self, store: AsyncSqliteStore, journal: SemanticWriteJournal) -> None:
        self._store, self._journal = store, journal

    async def prepare(self) -> None:
        await self._store.setup()

    async def read_source(self, namespace: tuple[str, ...], key: str) -> SemanticIndexEntry | None:
        item = await self._store.aget(namespace, key)
        return SemanticIndexEntry(item.value) if item is not None else None

    async def find_sources(
        self, namespace: tuple[str, ...], *, query: str, limit: int
    ) -> list[SemanticIndexEntry]:
        return [
            SemanticIndexEntry(item.value, item.score)
            for item in await self._store.asearch(namespace, query=query, limit=limit)
        ]

    async def pending(self, namespace: tuple[str, ...], key: str) -> bool:
        return await self._journal.pending(namespace, key)

    async def publish_source(
        self, namespace: tuple[str, ...], key: str, value: dict[str, Any]
    ) -> None:
        await self.publish_batch(namespace, {key: value})

    async def publish_batch(
        self, namespace: tuple[str, ...], values: dict[str, dict[str, Any]]
    ) -> None:
        await self._journal.put_batch(self._store, namespace, values)

    async def eligible_vectors(
        self,
        namespace: tuple[str, ...],
        sources: dict[str, tuple[int, str]],
        dimensions: int,
        *,
        query: list[float] | None = None,
        limit: int | None = None,
    ) -> list[str]:
        """Filter exact source revisions and interrupted writes before ranking or limiting."""
        if not sources:
            return []
        refs = {
            key: (version, digest, intent_key(namespace, key))
            for key, (version, digest) in sources.items()
        }
        score = "1 - vec_distance_cosine(v.embedding, ?)" if query is not None else "1"
        sql = f"""
            SELECT s.key, {score} AS score
            FROM json_each(?) AS allowed
            JOIN store s ON s.prefix = ? AND s.key = allowed.key
            JOIN store_vectors v ON v.prefix = s.prefix AND v.key = s.key
                                AND v.field_name = 'content'
            WHERE length(v.embedding) = ?
              AND json_extract(s.value, '$.source_id') = allowed.key
              AND json_extract(s.value, '$.source_version') = json_extract(allowed.value, '$[0]')
              AND json_extract(s.value, '$.source_digest') = json_extract(allowed.value, '$[1]')
              AND json_extract(s.value, '$.content') = json_extract(allowed.value, '$[1]')
              AND NOT EXISTS (SELECT 1 FROM zeek_service_meta
                              WHERE key = json_extract(allowed.value, '$[2]'))
        """
        params: list[Any] = [] if query is None else [array("f", query).tobytes()]
        params.extend((json.dumps(refs), ".".join(namespace), dimensions * 4))
        if query is not None:
            sql += " AND score > 0 ORDER BY score DESC, s.key LIMIT ?"
            params.append(limit)
        async with self._store.conn.execute(sql, params) as cursor:
            return [str(row[0]) for row in await cursor.fetchall()]


class SemanticIndexBackend:
    def __init__(self, database: Database, path: Path) -> None:
        self._path = path
        self._journal = SemanticWriteJournal(database)

    @asynccontextmanager
    async def open(
        self, dimensions: int, embeddings: Embeddings
    ) -> AsyncIterator[SemanticIndexSession]:
        async with AsyncSqliteStore.from_conn_string(
            str(self._path),
            index={"dims": dimensions, "embed": embeddings, "fields": ["content"]},
        ) as store:
            await store.conn.execute("PRAGMA foreign_keys=ON")
            yield SemanticIndexSession(store, self._journal)

    async def recover(self, authoritative_store: BaseStore) -> None:
        await self._journal.recover(authoritative_store)
