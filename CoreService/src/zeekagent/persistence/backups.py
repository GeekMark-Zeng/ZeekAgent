"""Verified SQLite backups and bounded retention for explicit maintenance."""

import asyncio
import hashlib
import json
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from zeekagent.domain.database_restore import BackupManifest
from zeekagent.domain.serialization import new_id, utc_now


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
        with backup_database.open("rb") as data:
            digest = hashlib.file_digest(data, "sha256").hexdigest()
        (destination / "manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": "zeek.backup/1",
                    "created_at": utc_now().isoformat(),
                    "application_revision": schema,
                    "database_sha256": digest,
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


def prune_backups(database: Path, retain: int) -> None:
    directory = database.parent / "backups"
    if not directory.is_dir():
        return
    if directory.resolve() != database.parent.resolve() / "backups":
        raise ValueError("The backup directory must not be redirected outside the data directory.")
    backups: list[tuple[float, Path]] = []
    for candidate in directory.iterdir():
        if candidate.is_symlink() or not re.fullmatch(r"backup_[0-9a-f]{32}", candidate.name):
            continue
        if candidate.resolve().parent != directory.resolve():
            continue
        try:
            source = candidate / "manifest.json"
            if source.stat().st_size > 65536:
                continue
            manifest = BackupManifest.model_validate_json(source.read_bytes())
            created_at = manifest.created_at.timestamp()
        except (OSError, ValueError):
            continue
        backups.append((created_at, candidate))
    for _, candidate in sorted(backups, reverse=True)[retain:]:
        shutil.rmtree(candidate)
