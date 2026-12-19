"""Transactional payload references shared by live storage and offline compaction."""

import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import closing

import aiosqlite

from zeekagent.adapters.storage.internal.persistence.checkpoint_codec import (
    STORAGE_TYPE,
    EncodedPayload,
    decode_payload,
    encode_payload,
)

PAYLOAD_INSERT = (
    "INSERT INTO zeek_checkpoint_payloads (digest, manifest) VALUES (?, ?) "
    "ON CONFLICT (digest) DO NOTHING"
)
CHUNK_INSERT = (
    "INSERT INTO zeek_checkpoint_chunks (digest, size, codec, content) VALUES (?, ?, ?, ?) "
    "ON CONFLICT (digest) DO NOTHING"
)
PART_INSERT = (
    "INSERT INTO zeek_checkpoint_parts (payload, chunk) VALUES (?, ?) "
    "ON CONFLICT (payload, chunk) DO NOTHING"
)
CHUNKS_SELECT = (
    "SELECT c.digest, c.size, c.codec, c.content FROM zeek_checkpoint_chunks c "
    "JOIN zeek_checkpoint_parts p ON p.chunk = c.digest WHERE p.payload = ?"
)


def schema_statements() -> list[str]:
    statements = [
        "CREATE TABLE IF NOT EXISTS zeek_checkpoint_payloads ("
        "digest BLOB PRIMARY KEY, manifest BLOB NOT NULL, "
        "refs INTEGER NOT NULL DEFAULT 0 CHECK (refs >= 0)) WITHOUT ROWID",
        "CREATE TABLE IF NOT EXISTS zeek_checkpoint_chunks ("
        "digest BLOB PRIMARY KEY, size INTEGER NOT NULL, codec TEXT NOT NULL, "
        "content BLOB NOT NULL, refs INTEGER NOT NULL DEFAULT 0 CHECK (refs >= 0)) WITHOUT ROWID",
        "CREATE TABLE IF NOT EXISTS zeek_checkpoint_parts ("
        "payload BLOB NOT NULL, chunk BLOB NOT NULL, PRIMARY KEY (payload, chunk)) WITHOUT ROWID",
        "CREATE INDEX IF NOT EXISTS ix_checkpoint_payload_refs ON zeek_checkpoint_payloads(refs)",
        "CREATE INDEX IF NOT EXISTS ix_checkpoint_chunk_refs ON zeek_checkpoint_chunks(refs)",
        "CREATE TRIGGER IF NOT EXISTS checkpoint_parts_insert AFTER INSERT ON "
        "zeek_checkpoint_parts BEGIN UPDATE zeek_checkpoint_chunks SET refs = refs + 1 "
        "WHERE digest = NEW.chunk; END",
        "CREATE TRIGGER IF NOT EXISTS checkpoint_parts_delete AFTER DELETE ON "
        "zeek_checkpoint_parts BEGIN UPDATE zeek_checkpoint_chunks SET refs = refs - 1 "
        "WHERE digest = OLD.chunk; END",
        "CREATE TRIGGER IF NOT EXISTS checkpoint_payload_delete AFTER DELETE ON "
        "zeek_checkpoint_payloads BEGIN DELETE FROM zeek_checkpoint_parts "
        "WHERE payload = OLD.digest; END",
    ]
    for table, column in (("checkpoints", "checkpoint"), ("writes", "value")):
        for event, alias, change in (("INSERT", "NEW", "+"), ("DELETE", "OLD", "-")):
            statements.append(
                f"CREATE TRIGGER IF NOT EXISTS zeek_{table}_{event.lower()} "
                f"AFTER {event} ON {table} WHEN {alias}.type = '{STORAGE_TYPE}' BEGIN "
                f"UPDATE zeek_checkpoint_payloads SET refs = refs {change} 1 "
                f"WHERE digest = {alias}.{column}; END"
            )
        statements.append(
            f"CREATE TRIGGER IF NOT EXISTS zeek_{table}_update "
            f"AFTER UPDATE OF type, {column} ON {table} BEGIN "
            "UPDATE zeek_checkpoint_payloads SET refs = refs - 1 "
            f"WHERE digest = OLD.{column} AND OLD.type = '{STORAGE_TYPE}'; "
            "UPDATE zeek_checkpoint_payloads SET refs = refs + 1 "
            f"WHERE digest = NEW.{column} AND NEW.type = '{STORAGE_TYPE}'; END"
        )
    return statements


def collection_statements(limit: int = 512) -> list[str]:
    if limit <= 0:
        raise ValueError("Checkpoint collection requires a positive batch size")
    return [
        "DELETE FROM zeek_checkpoint_payloads WHERE digest IN "
        f"(SELECT digest FROM zeek_checkpoint_payloads WHERE refs = 0 LIMIT {limit})",
        "DELETE FROM zeek_checkpoint_chunks WHERE digest IN "
        f"(SELECT digest FROM zeek_checkpoint_chunks WHERE refs = 0 LIMIT {limit * 8})",
    ]


async def checkpoint_io[T](
    conn: aiosqlite.Connection, operation: Callable[[sqlite3.Connection], T]
) -> T:
    """Use one turn of the same connection queue, including its cancellation ordering."""
    # aiosqlite exposes only single SQL statements publicly. Keep the driver-specific
    # dispatch here. The handle is used exclusively by its own worker, never the loop.
    submit: Callable[..., Awaitable[T]] = conn._execute
    return await submit(operation, conn._conn)


def persist_payload(conn: sqlite3.Connection, value: EncodedPayload) -> None:
    with closing(
        conn.execute("SELECT 1 FROM zeek_checkpoint_payloads WHERE digest = ?", (value.digest,))
    ) as cursor:
        if cursor.fetchone():
            return
    conn.executemany(CHUNK_INSERT, value.chunks).close()
    conn.execute(PAYLOAD_INSERT, (value.digest, value.manifest)).close()
    conn.executemany(PART_INSERT, [(value.digest, item[0]) for item in value.chunks]).close()


def store_payload(conn: sqlite3.Connection, typed: tuple[str, bytes]) -> tuple[str, bytes]:
    kind, raw = typed
    if kind == STORAGE_TYPE:
        raise ValueError("Checkpoint storage type is reserved")
    if len(raw) < 2048:
        return typed
    value = encode_payload(kind, raw)
    persist_payload(conn, value)
    return STORAGE_TYPE, value.digest


async def load_payload(conn: aiosqlite.Connection, kind: str, raw: bytes) -> tuple[str, bytes]:
    if kind != STORAGE_TYPE:
        return kind, raw

    def hydrate(db: sqlite3.Connection) -> tuple[str, bytes]:
        with closing(
            db.execute("SELECT manifest FROM zeek_checkpoint_payloads WHERE digest = ?", (raw,))
        ) as cursor:
            row = cursor.fetchone()
        if row is None:
            raise ValueError("Checkpoint payload is missing; recovery was not replayed.")
        with closing(db.execute(CHUNKS_SELECT, (raw,))) as cursor:
            chunks = cursor.fetchall()
        return decode_payload(raw, row[0], chunks)

    return await checkpoint_io(conn, hydrate)
