"""Offline backup, guarded restoration, review, and interrupted-replacement recovery."""

import asyncio
import json
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from filelock import FileLock, Timeout
from pydantic import JsonValue
from sqlalchemy import text

from zeekagent.adapters.storage.api.backups import create_backup
from zeekagent.adapters.storage.api.checkpoint_compaction import compact_copy
from zeekagent.adapters.storage.api.connections import Connections
from zeekagent.adapters.storage.api.database_schema import UPGRADE_SOURCES
from zeekagent.adapters.storage.api.database_upgrade import (
    SCHEMA_REVISION,
    require_current_database,
    revision_of,
    upgrade_copy,
    upgrade_staged,
)
from zeekagent.adapters.storage.api.restore_files import (
    copy_verified,
    digest,
    discard_stage,
    read_journal,
    recover_files,
    rescue_files,
    seal_database,
    validate_backup,
    workspace,
    write_json,
)
from zeekagent.adapters.storage.api.restore_guard import (
    GUARD_KEY,
    JOURNAL_NAME,
    checked_file,
    read_envelope,
    require_runtime_ready,
)
from zeekagent.adapters.storage.api.restore_state import (
    RestoreComparison,
    compare_restore,
    fence_restored_state,
)
from zeekagent.config import AppSettings
from zeekagent.domain.database_restore import BackupManifest, RestoreEnvelope, RestoreJournal
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json, new_id, utc_now

SourceStamp = list[tuple[int, int, int, int] | None]


class DatabaseSourceChanged(ValueError):
    """Offline replacement stopped before publishing its journal."""


def _source_stamp(directory: Path) -> SourceStamp:
    stamps: list[tuple[int, int, int, int] | None] = []
    for name in ("zeek.db", "zeek.db-wal"):
        path = checked_file(directory / name, exists=False)
        if path.exists():
            value = path.stat()
            stamps.append((value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns))
        else:
            stamps.append(None)
    return stamps


def _record_replacement(
    directory: Path, identifier: str, original: SourceStamp, operation: str
) -> None:
    stage, rescue = workspace(directory, identifier)
    staged_digest = digest(stage / "zeek.db")
    changed = f"The original database changed during {operation}. Its files were preserved."
    if _source_stamp(directory) != original:
        raise DatabaseSourceChanged(changed)
    previous = rescue_files(directory, rescue)
    if _source_stamp(directory) != original:
        raise DatabaseSourceChanged(f"{changed} The previous copy is in {rescue}.")
    journal = RestoreJournal(
        restore_id=identifier,
        data_directory=str(directory),
        staged_digest=staged_digest,
        previous_files=previous,
    )
    write_json(directory / JOURNAL_NAME, journal.model_dump(mode="json"))


class DatabaseMaintenance:
    def __init__(self, settings: AppSettings):
        self.settings = settings
        self.directory = settings.data_dir

    @contextmanager
    def locked(self) -> Iterator[None]:
        checked_file(self.directory, exists=False, directory=True)
        self.directory.mkdir(parents=True, exist_ok=True)
        lock_path = checked_file(self.directory / "service.lock", exists=False)
        try:
            with FileLock(str(lock_path), timeout=0, thread_local=False, is_singleton=False):
                yield
        except Timeout as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Stop the service before database maintenance.", 409
            ) from error

    def backup(self) -> Path:
        with self.locked():
            require_runtime_ready(self.directory)
            database = checked_file(self.directory / "zeek.db")
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
                revision = connection.execute(
                    "SELECT version_num FROM zeek_schema_version"
                ).fetchone()[0]
            return asyncio.run(create_backup(database, revision))

    def validate(self, source: Path) -> BackupManifest:
        return validate_backup(source.absolute())

    def compact(self, progress: Callable[[str, int], None] | None = None) -> dict[str, JsonValue]:
        """Install a lossless compact copy, retaining the original for rollback."""
        return self._replace_copy("compaction", compact_copy, progress)

    def upgrade(self, progress: Callable[[str, int], None] | None = None) -> dict[str, JsonValue]:
        return self._replace_copy("upgrade", upgrade_copy, progress)

    def _replace_copy(
        self,
        operation: str,
        build: Callable[[Path, Path, Callable[[str, int], None] | None], dict[str, JsonValue]],
        progress: Callable[[str, int], None] | None,
    ) -> dict[str, JsonValue]:
        with self.locked():
            require_runtime_ready(self.directory)
            database = checked_file(self.directory / "zeek.db")
            if operation == "upgrade":
                require_current_database(database, allow_upgrade_source=True)
                if revision_of(database) == SCHEMA_REVISION:
                    return {
                        "source_revision": SCHEMA_REVISION,
                        "target_revision": SCHEMA_REVISION,
                        "changed": False,
                    }
            if shutil.disk_usage(self.directory).free < database.stat().st_size * 3 + 134217728:
                raise ValueError(f"Insufficient free disk space for safe database {operation}")
            identifier = new_id("restore")
            stage, rescue = workspace(self.directory, identifier)
            marker = self.directory / JOURNAL_NAME
            original_stamp = _source_stamp(self.directory)
            stage.mkdir()
            try:
                result = build(database, stage, progress)
                if progress:
                    progress("preserve_original", 0)
                _record_replacement(self.directory, identifier, original_stamp, operation)
            except BaseException:
                if not marker.exists():
                    discard_stage(self.directory, identifier)
                raise
            recover_files(self.directory, "finish")
            result["original_directory"] = str(rescue)
            write_json(rescue / f"{operation}.json", result)
            return result

    async def _prepare(
        self,
        stage: Path,
        fields: dict[str, object],
        comparisons: RestoreComparison,
    ) -> RestoreEnvelope:
        staged = Connections(AppSettings(data_dir=stage), maintenance=True)
        await staged.open()
        try:
            assert staged.business is not None and staged.engine is not None
            async with staged.engine.connect() as connection:
                fields["restored_revision"] = await connection.scalar(
                    text("SELECT version_num FROM zeek_schema_version")
                )
            return await fence_restored_state(staged.business, fields, comparisons)
        finally:
            await staged.close()

    def restore(self, source: Path) -> RestoreEnvelope:
        source = source.absolute()
        with self.locked():
            marker = checked_file(self.directory / JOURNAL_NAME, exists=False)
            if marker.exists():
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Recover the interrupted restore before starting another.",
                    409,
                )
            original_stamp = _source_stamp(self.directory)
            manifest = validate_backup(source)
            origin = Path(manifest.data_directory)
            if origin != self.directory:
                raise ValueError(
                    "Restore into the backup's original data directory; "
                    "workspace migration uses export/import."
                )
            identifier = new_id("restore")
            stage, rescue = workspace(self.directory, identifier)
            stage.mkdir()
            try:
                if (
                    copy_verified(source / "zeek.db", stage / "zeek.db")
                    != "sha256:" + manifest.database_sha256
                ):
                    raise ValueError("The backup changed after validation.")
                if manifest.application_revision in UPGRADE_SOURCES:
                    upgrade_staged(stage / "zeek.db")
                created = utc_now()
                comparisons = compare_restore(
                    stage / "zeek.db", self.directory / "zeek.db", identifier, created
                )
                envelope = asyncio.run(
                    self._prepare(
                        stage,
                        {
                            "restore_id": identifier,
                            "created_at": created,
                            "data_directory": str(self.directory),
                            "backup_directory": str(source),
                            "backup_sha256": manifest.database_sha256,
                            "source_revision": manifest.application_revision,
                            "rescue_directory": str(rescue),
                        },
                        comparisons,
                    )
                )
                seal_database(stage / "zeek.db")
                _record_replacement(self.directory, identifier, original_stamp, "restore")
            except BaseException:
                if not marker.exists():
                    discard_stage(self.directory, identifier)
                raise
            recover_files(self.directory, "finish")
            return envelope

    def status(self) -> RestoreEnvelope | RestoreJournal | None:
        with self.locked():
            if checked_file(self.directory / JOURNAL_NAME, exists=False).exists():
                return read_journal(self.directory)
            return read_envelope(self.directory / "zeek.db")

    def activate(self, identifier: str, review_digest: str) -> RestoreEnvelope:
        with self.locked():
            if checked_file(self.directory / JOURNAL_NAME, exists=False).exists():
                raise ValueError("Finish or roll back the interrupted restore before activation.")
            database = checked_file(self.directory / "zeek.db")
            value = read_envelope(database)
            if value is None or (value.report.restore_id, value.review_digest) != (
                identifier,
                review_digest,
            ):
                raise ValueError("The restore identity or review digest changed.")
            if value.state == "activated":
                return value
            value.state, value.activated_at = "activated", utc_now()
            with closing(sqlite3.connect(database)) as connection:
                connection.execute("BEGIN IMMEDIATE")
                current = connection.execute(
                    "SELECT value_json FROM zeek_service_meta WHERE key=?", (GUARD_KEY,)
                ).fetchone()
                if current is None or json.loads(current[0])["review_digest"] != review_digest:
                    raise ValueError("The restore report changed before activation.")
                connection.execute(
                    "UPDATE zeek_service_meta SET value_json=? WHERE key=?",
                    (canonical_json(value.model_dump(mode="json")), GUARD_KEY),
                )
                connection.commit()
            return value

    def recover(self, action: str) -> RestoreEnvelope | None:
        with self.locked():
            recover_files(self.directory, action)
            # Rollback also supports a corrupt original database; never open it here.
            return read_envelope(self.directory / "zeek.db") if action == "finish" else None
