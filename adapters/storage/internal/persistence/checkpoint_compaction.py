"""Build a byte-verified compact copy without changing the stopped source database."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from zeekagent.adapters.storage.internal.persistence.checkpoint_codec import (
    STORAGE_TYPE,
    encode_payload,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_payload_validation import (
    load_verified_payload,
    validate_payloads,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_payloads import (
    CHUNK_INSERT,
    PART_INSERT,
    PAYLOAD_INSERT,
    collection_statements,
    schema_statements,
)
from zeekagent.adapters.storage.internal.persistence.database_schema import (
    SCHEMA_REVISION,
    require_current_database,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.upgrade import (
    install_coordination_tables,
)
from zeekagent.adapters.storage.internal.persistence.restore_files import seal_database
from zeekagent.adapters.storage.internal.persistence.restore_guard import checked_file

Progress = Callable[[str, int], None]


def compact_copy(database: Path, stage: Path, progress: Progress | None = None) -> dict[str, Any]:
    require_current_database(database, allow_compaction_source=True)
    working = checked_file(stage / "working.db", exists=False)
    result = checked_file(stage / "zeek.db", exists=False)
    if working.exists() or result.exists():
        raise ValueError("Compaction requires a fresh maintenance directory")
    if progress:
        progress("copy_database", 0)
    with (
        closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(working)) as target,
    ):
        source.backup(target, pages=4096)
        original_revision = target.execute(
            "SELECT version_num FROM zeek_schema_version"
        ).fetchone()[0]
        target.execute("PRAGMA journal_mode=DELETE")
        target.execute("PRAGMA recursive_triggers=ON")
        target.execute("PRAGMA cache_size=-16384")
        for statement in schema_statements():
            target.execute(statement)
        target.commit()
        counts: dict[str, int] = {}
        raw_bytes = 0
        for table, column in (("checkpoints", "checkpoint"), ("writes", "value")):
            position, count, batch_bytes = -1, 0, 0
            expected = target.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            while row := target.execute(
                f"SELECT rowid, type, {column} FROM {table} WHERE rowid > ? ORDER BY rowid LIMIT 1",
                (position,),
            ).fetchone():
                position, kind, raw = row
                if kind == STORAGE_TYPE:
                    load_verified_payload(target, raw)
                elif raw is not None and len(raw) >= 2048:
                    encoded = encode_payload(kind, raw)
                    if not target.execute(
                        "SELECT 1 FROM zeek_checkpoint_payloads WHERE digest = ?", (encoded.digest,)
                    ).fetchone():
                        target.executemany(CHUNK_INSERT, encoded.chunks)
                        target.execute(PAYLOAD_INSERT, (encoded.digest, encoded.manifest))
                        target.executemany(
                            PART_INSERT, [(encoded.digest, chunk[0]) for chunk in encoded.chunks]
                        )
                    # Verify bytes read from storage, before replacing the native row.
                    if load_verified_payload(target, encoded.digest) != (kind, raw):
                        raise ValueError("Checkpoint compaction changed serializer bytes")
                    target.execute(
                        f"UPDATE {table} SET type = ?, {column} = ? WHERE rowid = ?",
                        (STORAGE_TYPE, encoded.digest, position),
                    )
                    raw_bytes += len(raw)
                    batch_bytes += len(raw)
                count += 1
                if count % 200 == 0 or batch_bytes >= 64 * 1024 * 1024:
                    target.commit()
                    batch_bytes = 0
                if progress and count % 1000 == 0:
                    progress(table, count)
            if count != expected:
                raise ValueError("Checkpoint compaction changed the number of saved rows")
            counts[table] = count
        for statement in collection_statements(max(512, sum(counts.values()))):
            target.execute(statement)
        if original_revision != SCHEMA_REVISION:
            install_coordination_tables(target)
        target.commit()
        if progress:
            progress("vacuum", 0)
        target.execute("VACUUM INTO ?", (str(result),))
    seal_database(result)
    require_current_database(result, immutable=True)
    with closing(sqlite3.connect(result.as_uri() + "?mode=ro&immutable=1", uri=True)) as checked:
        payloads = validate_payloads(checked, progress)
    checked_file(working).unlink()
    return {
        "source_revision": original_revision,
        "target_revision": SCHEMA_REVISION,
        "source_bytes": database.stat().st_size,
        "compacted_bytes": result.stat().st_size,
        "checkpoints": counts["checkpoints"],
        "writes": counts["writes"],
        "verified_payloads": payloads,
        "converted_serializer_bytes": raw_bytes,
    }
