"""Normalize only stopped copies. Never point legacy maintenance at the original profile."""

import hashlib
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from zeekagent.adapters.storage.internal.persistence.database_schema import (
    UPGRADE_SOURCES,
    require_current_database,
)
from zeekagent.adapters.storage.internal.persistence.restore_guard import JOURNAL_NAME, checked_file
from zeekagent.config import AppSettings
from zeekagent.service.api.database_maintenance import DatabaseMaintenance

from .checkpoint_archive import REVISION, _check_copy


@dataclass(frozen=True)
class Source:
    path: Path
    original_digest: str
    revision: str
    maintenance: tuple[str, ...]


def directory(path: Path) -> Path:
    if not path.is_absolute() or ".." in path.parts or not path.name:
        raise ValueError("Use an absolute local maintenance path")
    if os.name == "nt":
        import win32file

        if (
            len(path.drive) != 2
            or win32file.GetDriveType(path.anchor) != win32file.DRIVE_FIXED
            or any(
                part.endswith((" ", ".")) or ":" in part or Path(part).is_reserved()
                for part in path.parts[1:]
            )
        ):
            raise ValueError("Use an unambiguous fixed-drive maintenance path")
    checked_file(path, directory=True)
    if not path.is_dir() or path.resolve(strict=True) != path:
        raise ValueError("Invalid maintenance directory")
    return path


def ensure_capacity(path: Path, required: int) -> None:
    if shutil.disk_usage(path).free < required + 128 * 1024 * 1024:
        raise ValueError("Insufficient free space for a safe offline transfer")


def revision_of(path: Path) -> str:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='view' LIMIT 1").fetchone():
            raise ValueError("Unsupported source schema")
        items = db.execute("SELECT version_num FROM zeek_schema_version").fetchall()
        if len(items) != 1 or items[0][0] not in UPGRADE_SOURCES | {"current-10", REVISION}:
            raise ValueError("Unsupported source revision")
        return str(items[0][0])


def check_assets(path: Path) -> Path:
    directory(path)
    if any(
        os.path.lexists(path / name)
        for name in ("zeek.db", "service.lock", JOURNAL_NAME, "native.sqlite3")
    ):
        raise ValueError("Supply a separate data-only asset copy, never a service directory")
    return path


@contextmanager
def normalize(copy: Path, scratch: Path) -> Iterator[Source]:
    """Run the original revision-specific maintenance only in disposable staging."""
    directory(scratch)
    before = _check_copy(copy)
    revision = revision_of(copy)
    require_current_database(copy, immutable=True, allow_compaction_source=True)
    if revision == REVISION:
        yield Source(copy, before, revision, ())
    else:
        size = copy.stat().st_size
        ensure_capacity(scratch, 5 * size)
        with tempfile.TemporaryDirectory(dir=scratch, prefix="legacy-") as folder:
            stage = Path(folder)
            database = stage / "zeek.db"
            with copy.open("rb") as source, database.open("xb") as out:
                shutil.copyfileobj(source, out, length=1024 * 1024)
                out.flush()
                os.fsync(out.fileno())
            with database.open("rb") as saved:
                if hashlib.file_digest(saved, "sha256").hexdigest() != before:
                    raise ValueError("The source copy changed during staging")
            maintenance = DatabaseMaintenance(AppSettings(data_dir=stage))
            steps = []
            if revision == "current-10":
                maintenance.compact()
                steps.append("compact")
            if revision_of(database) in UPGRADE_SOURCES:
                backup = maintenance.backup()
                maintenance.validate(backup)
                steps.append("backup")
                maintenance.upgrade()
                steps.append("upgrade")
            require_current_database(database, immutable=True)
            if revision_of(database) != REVISION:
                raise ValueError("The upgrade did not reach the current revision")
            target = stage / "upgraded.db"
            if any(
                Path(str(database) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")
            ):
                raise ValueError("The scratch database did not close cleanly")
            database.rename(target)
            yield Source(target, before, revision, tuple(steps))
    if _check_copy(copy) != before:
        raise ValueError("The original database changed during export")
