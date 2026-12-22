"""Offline checkpoint export for a stopped, privately held copy of a current-26 database.

Importers must obtain the returned digest from the maintenance process independently of
the transport stream. The stream contains private history and belongs in protected staging.
"""

import hashlib
import os
import sqlite3
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from importlib.metadata import version
from pathlib import Path
from typing import Any, BinaryIO

from zeekagent.adapters.storage.internal.persistence.restore_guard import (
    GUARD_KEY,
    JOURNAL_NAME,
    PENDING_RUNS_KEY,
    checked_file,
)
from zeekagent.domain.database_restore import RestoreEnvelope
from zeekagent.domain.serialization import canonical_json, content_digest

from .checkpoint_blocks import BlockWriter
from .checkpoint_values import MAX_PAYLOAD, decode, read_json

FRAMEWORK = {
    "langgraph": "1.3.3",
    "langgraph-checkpoint": "4.3.2",
    "langgraph-checkpoint-sqlite": "3.2.0",
}
FORMAT = "zeek-checkpoint-transfer/1"
REVISION = "current-26"
# Select only run-bound state. Never export credentials, event-signing keys or provider secrets.
FACTS = {
    "invocation": ("zeek_invocations", ("generation",)),
    "attempt": ("zeek_attempts", ("invocation_id", "kind")),
    "operation": ("zeek_operations", ()),
    "process": ("zeek_processes", ("operation_id",)),
    "approval": ("zeek_approvals", ("operation_id",)),
    "input": ("zeek_run_inputs", ("expected_generation",)),
}


def _require_local(path: Path) -> None:
    if os.name == "nt":
        import win32file

        if (
            len(path.drive) != 2
            or path.drive[1] != ":"
            or win32file.GetDriveType(path.anchor) != win32file.DRIVE_FIXED
        ):
            raise ValueError("The offline handoff requires a local fixed drive")
        if any(
            part.endswith((" ", ".")) or ":" in part or Path(part).is_reserved()
            for part in path.parts[1:]
        ):
            raise ValueError("An ambiguous Windows path cannot be a handoff source")
    for component in reversed(path.parents):
        if component.is_symlink() or component.is_junction():
            raise ValueError("Refusing a redirected handoff path")
    checked_file(path)
    canonical = path.resolve(strict=True)
    if canonical != path or canonical.name.casefold() == "zeek.db":
        raise ValueError("Use a separate stopped backup, never the service database path")


def _check_copy(path: Path) -> str:
    _require_local(path)
    if any(
        os.path.lexists(candidate)
        for candidate in (
            path.parent / JOURNAL_NAME,
            Path(str(path) + "-wal"),
            Path(str(path) + "-shm"),
            Path(str(path) + "-journal"),
        )
    ):
        raise ValueError("The source is not a closed, self-contained snapshot")
    with path.open("rb") as raw:
        return hashlib.file_digest(raw, "sha256").hexdigest()


def _meta(db: sqlite3.Connection, key: str) -> Any:
    row = db.execute("SELECT value_json FROM zeek_service_meta WHERE key=?", (key,)).fetchone()
    return None if row is None else read_json(row[0])


def _check_database(db: sqlite3.Connection) -> set[str]:
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_PAYLOAD)
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='view' LIMIT 1").fetchone():
        raise ValueError("Legacy database contains unsupported views")
    if [row[0] for row in db.execute("PRAGMA integrity_check")] != ["ok"]:
        raise ValueError("Source database integrity failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Source database has broken references")
    if [r[0] for r in db.execute("SELECT version_num FROM zeek_schema_version")] != [REVISION]:
        raise ValueError("The source needs offline maintenance before export")
    if (
        _meta(db, "framework_versions") != FRAMEWORK
        or {pkg: version(pkg) for pkg in FRAMEWORK} != FRAMEWORK
    ):
        raise ValueError("Use the exact legacy framework for the snapshot")
    restore = _meta(db, GUARD_KEY)
    if restore is not None:
        try:
            envelope = RestoreEnvelope.model_validate(restore)
        except ValueError:
            raise ValueError("Invalid restore envelope") from None
        if content_digest(envelope.report.model_dump(mode="json")) != envelope.review_digest:
            raise ValueError("Invalid restore report digest")
        if envelope.state != "activated":
            raise ValueError("Pending restore review blocks migration")
    protected = _meta(db, PENDING_RUNS_KEY)
    if protected is not None and (
        not isinstance(protected, list) or not all(isinstance(k, str) for k in protected)
    ):
        raise ValueError("Unrecognized restore protection")
    return set(protected or [])


def _current(row: sqlite3.Row, *columns: str) -> dict[str, Any]:
    item = read_json(row["snapshot_json"])
    if any(item.get(column) != row[column] for column in ("id", "status", *columns)):
        raise ValueError("Stored identity does not match the resource snapshot")
    return item


def _runs(db: sqlite3.Connection, protected: set[str]) -> Iterator[dict[str, Any]]:
    query = """
        SELECT r.*, t.session_id AS owner_session, t.graph_version, t.config_digest,
               c.digest, c.snapshot_json AS configuration, s.active_run_id
        FROM zeek_runs r
        LEFT JOIN zeek_graph_threads t ON t.thread_id=r.thread_id
        LEFT JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
        LEFT JOIN zeek_sessions s ON s.id=r.session_id
        ORDER BY r.id
    """
    for row in db.execute(query):
        run = _current(
            row,
            "version",
            "generation",
            "session_id",
            "thread_id",
            "graph_version",
            "config_digest",
        )
        if (
            row["owner_session"] != run["session_id"]
            or row["digest"] != run["config_digest"]
            or content_digest(read_json(row["configuration"])) != row["digest"]
        ):
            raise ValueError("Inconsistent frozen run configuration")
        yield {
            "kind": "run",
            "snapshot": run,
            "requires_review": row["id"] in protected,
            "owns_slot": (
                row["slot_session_id"] == row["session_id"]
                and row["active_run_id"] == row["id"]
                and row["worker_owner"] is None
            ),
        }


def _facts(db: sqlite3.Connection) -> Iterator[dict[str, Any]]:
    for category, (table, columns) in FACTS.items():
        for row in db.execute(f"SELECT * FROM {table} WHERE run_id IS NOT NULL ORDER BY id"):
            snapshot = _current(row, "run_id", *columns)
            if category == "operation":
                if row["owner_key"] != "run:" + row["run_id"]:
                    raise ValueError("Operation ownership mismatch")
                snapshot["logical_key"] = row["logical_key"]
            yield {"kind": "fact", "category": category, "snapshot": snapshot}
    for row in db.execute("SELECT * FROM zeek_run_questions ORDER BY id"):
        data = dict(row)
        data["input_schema"] = read_json(data["input_schema"])
        yield {"kind": "fact", "category": "question", "snapshot": data}
    for row in db.execute("SELECT * FROM zeek_run_continuations ORDER BY run_id"):
        yield {
            "kind": "fact",
            "category": "continuation",
            "snapshot": {
                "id": row["run_id"],
                "run_id": row["run_id"],
                "status": row["status"],
                "payload": read_json(row["payload"]),
            },
        }


def _native(db: sqlite3.Connection) -> Iterator[dict[str, Any]]:
    for row in db.execute(
        "SELECT * FROM checkpoints ORDER BY thread_id,checkpoint_ns,checkpoint_id"
    ):
        key = {k: row[k] for k in ("thread_id", "checkpoint_ns", "checkpoint_id")}
        try:
            payload = decode(db, row["type"], row["checkpoint"])
        except (TypeError, ValueError, KeyError) as error:
            raise ValueError(f"Unsupported or damaged checkpoint {row['checkpoint_id']}") from error
        yield {
            "kind": "checkpoint",
            "key": key,
            "parent_id": row["parent_checkpoint_id"],
            "metadata": read_json(row["metadata"]) if row["metadata"] is not None else {},
            "payload": payload,
        }
    order = "thread_id,checkpoint_ns,checkpoint_id,task_path,task_id,idx"
    for row in db.execute("SELECT * FROM writes ORDER BY " + order):
        key = {k: row[k] for k in ("thread_id", "checkpoint_ns", "checkpoint_id")}
        try:
            payload = decode(db, row["type"], row["value"])
        except (TypeError, ValueError, KeyError) as error:
            raise ValueError(
                f"Unsupported or damaged pending write {row['checkpoint_id']}:{row['idx']}"
            ) from error
        yield {
            "kind": "write",
            "key": key,
            "task_path": row["task_path"],
            "task_id": row["task_id"],
            "index": row["idx"],
            "channel": row["channel"],
            "payload": payload,
        }


def _records(db: sqlite3.Connection) -> Iterator[dict[str, Any]]:
    protected = _check_database(db)
    yield from _runs(db, protected)
    yield from _facts(db)
    yield from _native(db)


def export_checkpoints(
    source: Path, output: BinaryIO, blocks: BlockWriter | None = None
) -> dict[str, Any]:
    """Stream data-only records. Incomplete streams never obtain a manifest."""
    source = source.absolute()
    origin = _check_copy(source)
    digest = hashlib.sha256()
    counts = Counter()
    uri = source.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        for row in _records(db):
            body = (canonical_json(row) + "\n").encode()
            if len(body) > MAX_PAYLOAD:
                raise ValueError("Oversized checkpoint transfer record")
            wire = body if blocks is None else blocks.encode(row["kind"], body)
            if output.write(wire) != len(wire):
                raise OSError("Incomplete checkpoint transfer")
            digest.update(body)
            counts[row.get("category", row["kind"])] += 1
    if _check_copy(source) != origin:
        raise ValueError("Source changed during export")
    return {
        "format": FORMAT,
        "revision": REVISION,
        "framework": dict(FRAMEWORK),
        "source_sha256": origin,
        "archive_sha256": digest.hexdigest(),
        "counts": dict(counts),
    }
