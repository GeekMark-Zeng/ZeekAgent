"""Own native semantic-index connections while preserving journaled publication."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from langgraph.store.base import BaseStore
from langgraph.store.sqlite import AsyncSqliteStore

from zeekagent.modules.storage.internal.application.semantic_writes import SemanticWriteJournal
from zeekagent.modules.storage.internal.persistence.transactions import Database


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
        await self._journal.put(self._store, namespace, key, value)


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
