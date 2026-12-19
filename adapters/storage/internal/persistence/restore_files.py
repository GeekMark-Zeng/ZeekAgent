"""Verify and replace stopped SQLite file sets behind a durable restoration journal."""

import hashlib
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

from pydantic import JsonValue

from zeekagent.adapters.storage.internal.persistence.checkpoint_payload_validation import (
    validate_payloads,
)
from zeekagent.adapters.storage.internal.persistence.database_schema import require_current_database
from zeekagent.adapters.storage.internal.persistence.restore_guard import JOURNAL_NAME, checked_file
from zeekagent.domain.database_restore import BackupManifest, RescuedFile, RestoreJournal
from zeekagent.domain.serialization import canonical_json, new_id

DATABASE_FILES: tuple[Literal["zeek.db", "zeek.db-wal", "zeek.db-shm"], ...] = (
    "zeek.db",
    "zeek.db-wal",
    "zeek.db-shm",
)


def digest(path: Path) -> str:
    checked_file(path)
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def sync_directory(directory: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_json(path: Path, value: JsonValue) -> None:
    checked_file(path, exists=False)
    temporary = path.with_name(path.name + "." + new_id("tmp"))
    checked_file(temporary, exists=False)
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(canonical_json(value))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    sync_directory(path.parent)


def workspace(directory: Path, restore_id: str) -> tuple[Path, Path]:
    stage = directory / ("." + restore_id)
    rescue = directory / ("rescue_" + restore_id.removeprefix("restore_"))
    for path in (stage, rescue):
        checked_file(path, exists=False, directory=True)
        if path.resolve().parent != directory.resolve():
            raise ValueError(
                "Restore work directories must stay within the selected data directory."
            )
    return stage, rescue


def validate_backup(backup: Path) -> BackupManifest:
    manifest_path = checked_file(backup / "manifest.json")
    if manifest_path.stat().st_size > 65536:
        raise ValueError("The backup manifest exceeds its limit.")
    manifest = BackupManifest.model_validate_json(manifest_path.read_bytes())
    source = checked_file(backup / "zeek.db")
    if any(checked_file(backup / name, exists=False).exists() for name in DATABASE_FILES[1:]):
        raise ValueError("A completed backup cannot depend on WAL or SHM sidecars.")
    if digest(source) != "sha256:" + manifest.database_sha256:
        raise ValueError("The backup database digest does not match its manifest.")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("The backup database failed its integrity check.")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("The backup database has broken foreign keys.")
        present = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name='zeek_schema_version'"
        ).fetchone()
        revision = (
            connection.execute("SELECT version_num FROM zeek_schema_version").fetchone()[0]
            if present
            else None
        )
        if revision != manifest.application_revision:
            raise ValueError("The backup schema revision does not match its manifest.")
    require_current_database(source, immutable=True, allow_upgrade_source=True)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
        validate_payloads(connection)
    return manifest


def copy_verified(source: Path, target: Path) -> str:
    checked_file(source)
    checked_file(target, exists=False)
    before = source.stat()
    expected = digest(source)
    with source.open("rb") as original, target.open("xb") as output:
        shutil.copyfileobj(original, output, length=1024 * 1024)
        output.flush()
        os.fsync(output.fileno())
    after = source.stat()
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
    ) or digest(target) != expected:
        raise ValueError("A database file changed while it was being copied.")
    return expected


def rescue_files(directory: Path, rescue: Path) -> list[RescuedFile]:
    rescue.mkdir()
    values = []
    for name in DATABASE_FILES:
        path = checked_file(directory / name, exists=False)
        if path.exists():
            values.append(RescuedFile(name=name, digest=copy_verified(path, rescue / name)))
    write_json(
        rescue / "manifest.json",
        {
            "schema_version": "zeek.restore-rescue/1",
            "data_directory": str(directory),
            "files": [value.model_dump(mode="json") for value in values],
        },
    )
    sync_directory(directory)
    return values


def seal_database(database: Path) -> None:
    with closing(sqlite3.connect(database)) as connection:
        result = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if result is not None and result[0] != 0:
            raise ValueError("The staged database still has active readers.")
        connection.execute("PRAGMA journal_mode=DELETE")
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("The staged database failed its integrity check.")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("The staged database has broken foreign keys.")
    with database.open("r+b") as stream:
        os.fsync(stream.fileno())
    sync_directory(database.parent)


def read_journal(directory: Path) -> RestoreJournal:
    path = checked_file(directory / JOURNAL_NAME)
    if path.stat().st_size > 65536:
        raise ValueError("The restore journal exceeds its size limit.")
    journal = RestoreJournal.model_validate_json(path.read_bytes())
    if Path(journal.data_directory) != directory or len(
        {item.name for item in journal.previous_files}
    ) != len(journal.previous_files):
        raise ValueError("The restore journal has another data directory or duplicate file names.")
    return journal


def recover_files(directory: Path, action: str) -> None:
    if action not in {"finish", "rollback"}:
        raise ValueError("Choose finish or rollback for an interrupted restore.")
    journal = read_journal(directory)
    stage, rescue = workspace(directory, journal.restore_id)
    for name in DATABASE_FILES:
        checked_file(directory / name, exists=False)
    for item in journal.previous_files:
        if digest(rescue / item.name) != item.digest:
            raise ValueError("The rescue file set is damaged; automatic replacement is blocked.")
    if action == "finish":
        prepared = stage / "zeek.db"
        if digest(prepared) != journal.staged_digest:
            raise ValueError("The prepared restore database changed.")
        install = stage / "install.db"
        if install.exists():
            checked_file(install).unlink()
        copy_verified(prepared, install)
        for name in DATABASE_FILES[1:]:
            path = directory / name
            if path.exists():
                checked_file(path).unlink()
        checked_file(directory / "zeek.db", exists=False)
        os.replace(install, directory / "zeek.db")
        if digest(directory / "zeek.db") != journal.staged_digest:
            raise ValueError("The installed restore database did not verify.")
    else:
        names = {item.name for item in journal.previous_files}
        for name in DATABASE_FILES:
            target = directory / name
            checked_file(target, exists=False)
            if name in names:
                temporary = rescue / (name + ".rollback")
                if temporary.exists():
                    checked_file(temporary).unlink()
                copy_verified(rescue / name, temporary)
                os.replace(temporary, target)
            elif target.exists():
                checked_file(target).unlink()
    sync_directory(directory)
    checked_file(directory / JOURNAL_NAME).unlink()
    sync_directory(directory)
    discard_stage(directory, journal.restore_id)


def discard_stage(directory: Path, identifier: str) -> None:
    # Only this restore's verified, exclusively allocated stage is removed.
    stage, _ = workspace(directory, identifier)
    if stage.exists():
        shutil.rmtree(stage)
