"""Verified SQLite backups and bounded retention for explicit maintenance."""

import asyncio
import hashlib
import json
import re
import shutil
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

from zeekagent.adapters.storage.internal.persistence.restore_guard import checked_file
from zeekagent.domain.database_restore import BackupManifest
from zeekagent.domain.serialization import new_id, utc_now

type BackupCandidate = tuple[datetime, Path, str]


def _database_sha256(path: Path, stopping: Event | None = None) -> str:
    with path.open("rb") as data:
        if stopping is None:
            return hashlib.file_digest(data, "sha256").hexdigest()
        digest = hashlib.sha256()
        while not stopping.is_set():
            block = data.read(1024 * 1024)
            if not block:
                return digest.hexdigest()
            digest.update(block)
    raise InterruptedError("Backup rotation stopped")


def _backup(database: Path, schema: str) -> Path:
    destination = database.parent / "backups" / new_id("backup")
    if not destination.resolve().is_relative_to(database.parent.resolve()):
        raise ValueError("The backup directory must stay within the service data directory.")
    destination.mkdir(parents=True)
    backup_database = destination / "zeek.db"
    try:
        with (
            closing(sqlite3.connect(database)) as source,
            closing(sqlite3.connect(backup_database)) as target,
        ):
            source.backup(target)
        # Offline backups hold the data-directory lock. Resolve repeated clock ticks
        # from persisted manifests so separate maintenance processes agree on the order.
        occupied = {stamp for stamp, _, _ in _backup_candidates(database)}
        created_at = utc_now()
        while created_at in occupied:
            created_at += timedelta(microseconds=1)
        (destination / "manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": "zeek.backup/1",
                    "created_at": created_at.isoformat(),
                    "application_revision": schema,
                    "database_sha256": _database_sha256(backup_database),
                    "data_directory": str(database.parent.resolve()),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except BaseException:
        shutil.rmtree(destination)
        raise
    return destination


async def create_backup(database: Path, schema: str) -> Path:
    return await asyncio.to_thread(_backup, database, schema)


def _backup_candidates(database: Path) -> list[BackupCandidate]:
    directory = database.parent / "backups"
    if not directory.is_dir():
        return []
    origin = database.parent.resolve()
    if directory.resolve() != origin / "backups":
        raise ValueError("The backup directory must not be redirected outside the data directory.")
    backups: list[BackupCandidate] = []
    for candidate in directory.iterdir():
        if not re.fullmatch(r"backup_[0-9a-f]{32}", candidate.name):
            continue
        try:
            checked_file(candidate, directory=True)
            if {entry.name for entry in candidate.iterdir()} != {"manifest.json", "zeek.db"}:
                continue
            checked_file(candidate / "zeek.db")
            source = checked_file(candidate / "manifest.json")
            if source.stat().st_size > 65536:
                continue
            manifest = BackupManifest.model_validate_json(source.read_bytes())
            if Path(manifest.data_directory) == origin:
                backups.append(
                    (manifest.created_at.astimezone(UTC), candidate, manifest.database_sha256)
                )
        except (OSError, ValueError, OverflowError):
            continue
    return backups


def _rotate(backups: list[BackupCandidate], retain: int, stopping: Event | None) -> None:
    if len(backups) <= retain:
        return
    verified = 0
    cutoff: datetime | None = None
    for created_at, candidate, checksum in sorted(backups, key=lambda row: row[0], reverse=True):
        if stopping is not None and stopping.is_set():
            return
        try:
            payload = checked_file(candidate / "zeek.db")
            if _database_sha256(payload, stopping) != checksum:
                continue
            if verified < retain:
                verified += 1
                cutoff = created_at
                continue
            # Random directory names cannot break ties between older-format backups.
            if created_at == cutoff:
                continue
            if {entry.name for entry in candidate.iterdir()} != {"manifest.json", "zeek.db"}:
                continue
            if stopping is not None and stopping.is_set():
                return
            payload.unlink()
            (candidate / "manifest.json").unlink()
            candidate.rmdir()
        except (OSError, ValueError):
            continue


def prune_backups(database: Path, retain: int) -> None:
    _rotate(_backup_candidates(database), retain, None)


@asynccontextmanager
async def background_backup_rotation(database: Path, retain: int) -> AsyncIterator[None]:
    candidates = await asyncio.to_thread(_backup_candidates, database)
    if len(candidates) <= retain:
        yield
        return
    stopping = Event()
    rotation = asyncio.get_running_loop().run_in_executor(
        None, _rotate, candidates, retain, stopping
    )
    try:
        yield
    finally:
        stopping.set()
        # Keep data-directory ownership until the file worker has stopped.
        try:
            await asyncio.shield(rotation)
        except asyncio.CancelledError:
            await rotation
            raise
