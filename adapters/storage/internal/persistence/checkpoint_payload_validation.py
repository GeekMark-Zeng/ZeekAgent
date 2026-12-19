"""Validate compact checkpoint references before offline installation or restoration."""

import sqlite3
from collections.abc import Callable

import ormsgpack

from zeekagent.adapters.storage.internal.persistence.checkpoint_codec import (
    STORAGE_TYPE,
    decode_payload,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_payloads import CHUNKS_SELECT

Progress = Callable[[str, int], None]


def load_verified_payload(connection: sqlite3.Connection, digest: bytes) -> tuple[str, bytes]:
    row = connection.execute(
        "SELECT manifest FROM zeek_checkpoint_payloads WHERE digest = ?", (digest,)
    ).fetchone()
    if row is None:
        raise ValueError("Missing compact checkpoint payload")
    chunks = connection.execute(CHUNKS_SELECT, (digest,)).fetchall()
    if set(ormsgpack.unpackb(row[0])[2]) != {chunk[0] for chunk in chunks}:
        raise ValueError("Checkpoint payload references do not match its manifest")
    return decode_payload(digest, row[0], chunks)


def validate_payloads(connection: sqlite3.Connection, progress: Progress | None = None) -> int:
    references = (
        "SELECT checkpoint AS digest FROM checkpoints WHERE type = ? "
        "UNION ALL SELECT value AS digest FROM writes WHERE type = ?"
    )
    parameters = (STORAGE_TYPE, STORAGE_TYPE)
    broken = connection.execute(
        "WITH actual AS (" + references + ") "
        "SELECT 1 FROM actual a LEFT JOIN zeek_checkpoint_payloads p ON p.digest = a.digest "
        "WHERE p.digest IS NULL LIMIT 1",
        parameters,
    ).fetchone()
    mismatch = connection.execute(
        "WITH actual AS (" + references + "), counts AS "
        "(SELECT digest, COUNT(*) AS refs FROM actual GROUP BY digest) "
        "SELECT 1 FROM zeek_checkpoint_payloads p LEFT JOIN counts c ON c.digest = p.digest "
        "WHERE p.refs != COALESCE(c.refs, 0) LIMIT 1",
        parameters,
    ).fetchone()
    chunk_mismatch = connection.execute(
        "WITH counts AS (SELECT chunk, COUNT(*) AS refs FROM zeek_checkpoint_parts GROUP BY chunk) "
        "SELECT 1 FROM zeek_checkpoint_chunks c LEFT JOIN counts p ON c.digest = p.chunk "
        "WHERE c.refs != COALESCE(p.refs, 0) LIMIT 1"
    ).fetchone()
    if broken or mismatch or chunk_mismatch:
        raise ValueError("Checkpoint reference accounting failed verification")
    count = 0
    for (digest,) in connection.execute("SELECT digest FROM zeek_checkpoint_payloads"):
        load_verified_payload(connection, digest)
        count += 1
        if progress and count % 1000 == 0:
            progress("verify_payloads", count)
    return count
