"""Native ownership locks, current schema initialization and explicit SQLite backups."""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest
from sqlalchemy import insert, select

from zeekagent.adapters.storage.internal.persistence import tables as tables
from zeekagent.adapters.storage.internal.persistence.backups import create_backup, prune_backups
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.database_schema import SCHEMA_REVISION
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_a_second_open_cannot_replace_the_same_owners_live_database(tmp_path: Path):
    owner = Connections(AppSettings(data_dir=tmp_path))
    await owner.open()
    database = owner.business
    try:
        with pytest.raises(ServiceError) as conflict:
            await owner.open()
        assert conflict.value.code == ErrorCode.DEPENDENCY_CONFLICT
        assert owner.business is database and await owner.ready()
    finally:
        await owner.close()
    await owner.open()
    try:
        assert owner.business is not database and await owner.ready()
    finally:
        await owner.close()


async def test_only_one_service_can_own_a_data_directory_and_shutdown_releases_it(tmp_path: Path):
    first = Connections(AppSettings(data_dir=tmp_path))
    second = Connections(AppSettings(data_dir=tmp_path))
    await first.open()
    try:
        with pytest.raises(ServiceError) as error:
            await second.open()
        assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    finally:
        await first.close()
    await second.open()
    try:
        assert await second.ready()
    finally:
        await second.close()


async def test_unrecognized_database_is_rejected_without_changing_its_bytes(tmp_path: Path):
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE preserved (value TEXT)")
        connection.execute("INSERT INTO preserved VALUES ('existing data')")
        connection.commit()
    original = database.read_bytes()
    instance = Connections(AppSettings(data_dir=tmp_path))
    with pytest.raises(RuntimeError, match="fresh data directory"):
        await instance.open()
    assert database.read_bytes() == original
    assert not (tmp_path / "backups").exists()


async def test_pre_removal_format_is_rejected_without_rewriting_frozen_progress(tmp_path: Path):
    original_service = Connections(AppSettings(data_dir=tmp_path))
    await original_service.open()
    await original_service.close()
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("UPDATE zeek_schema_version SET version_num = 'current-7'")
        connection.execute("CREATE TABLE preserved (value TEXT)")
        connection.execute("INSERT INTO preserved VALUES ('checkpoint-and-receipts')")
        connection.commit()
    original = database.read_bytes()
    instance = Connections(AppSettings(data_dir=tmp_path))
    try:
        with pytest.raises(RuntimeError, match="fresh data directory"):
            await instance.open()
    finally:
        await instance.close()
    assert database.read_bytes() == original
    assert not (tmp_path / "backups").exists()


async def test_restart_preserves_records_and_epoch_without_reinitializing(tmp_path: Path):
    settings = AppSettings(data_dir=tmp_path)
    first = Connections(settings)
    await first.open()
    assert first.business is not None
    async with first.business.transaction() as transaction:
        await transaction.connection.execute(
            insert(tables.service_meta).values(
                key="retained", value_json={"content": "Persistent value"}
            )
        )
        epoch = await transaction.connection.scalar(
            select(tables.service_meta.c.value_json).where(
                tables.service_meta.c.key == "event_epoch"
            )
        )
    await first.close()
    second = Connections(settings)
    await second.open()
    try:
        assert second.engine is not None
        async with second.engine.connect() as connection:
            assert await connection.scalar(
                select(tables.service_meta.c.value_json).where(
                    tables.service_meta.c.key == "retained"
                )
            ) == {"content": "Persistent value"}
            assert (
                await connection.scalar(
                    select(tables.service_meta.c.value_json).where(
                        tables.service_meta.c.key == "event_epoch"
                    )
                )
                == epoch
            )
        assert not list((tmp_path / "backups").glob("backup_*"))
    finally:
        await second.close()


async def test_backup_retention_preserves_unrelated_user_files(tmp_path: Path):
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE sample (value INTEGER)")
        connection.commit()
    (tmp_path / "backups" / "user-files").mkdir(parents=True)
    marker = tmp_path / "backups" / "user-files" / "keep.txt"
    marker.write_text("Keep this unrelated file.")
    backups = [await create_backup(database, SCHEMA_REVISION) for _ in range(6)]
    prune_backups(database, retain=5)
    # Backups created within one clock tick can share a timestamp.
    assert sum(item.exists() for item in backups) == 5
    assert all(path.exists() for path in backups[1:])
    assert marker.read_text() == "Keep this unrelated file."


async def test_rotation_retains_latest_contents_when_the_backup_clock_repeats(
    tmp_path, monkeypatch
):
    from zeekagent.adapters.storage.internal.persistence import backups

    clock_tick = datetime(2026, 1, 10, tzinfo=UTC)
    monkeypatch.setattr(backups, "utc_now", lambda: clock_tick)
    names = iter(["backup_" + "f" * 32, "backup_" + "0" * 32])
    monkeypatch.setattr(backups, "new_id", lambda _: next(names))
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as source:
        source.execute("CREATE TABLE history (value INTEGER)")
        older = await create_backup(database, SCHEMA_REVISION)
        source.execute("INSERT INTO history VALUES (2)")
        source.commit()
        latest = await create_backup(database, SCHEMA_REVISION)

    prune_backups(database, retain=1)

    assert latest.is_dir()
    with closing(sqlite3.connect((latest / "zeek.db").as_uri() + "?mode=ro", uri=True)) as kept:
        assert kept.execute("SELECT value FROM history").fetchall() == [(2,)]
    assert not older.exists()


async def test_ambiguous_legacy_backups_survive_until_a_strictly_newer_backup_exists(tmp_path):
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as source:
        source.execute("CREATE TABLE history (value INTEGER)")
    tied = [await create_backup(database, SCHEMA_REVISION) for _ in range(2)]
    for backup in tied:
        path = backup / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["created_at"] = "2020-01-01T12:00:00+00:00"
        path.write_text(json.dumps(manifest), encoding="utf-8")

    prune_backups(database, retain=1)
    assert all((backup / "zeek.db").is_file() for backup in tied)

    newest = await create_backup(database, SCHEMA_REVISION)
    prune_backups(database, retain=1)
    assert (newest / "zeek.db").is_file()
    assert not any(backup.exists() for backup in tied)


@pytest.mark.parametrize("damage", ["missing", "checksum", "foreign"])
async def test_unusable_newer_backup_cannot_displace_a_local_copy(tmp_path: Path, damage: str):
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE inventory (value TEXT)")
        connection.commit()
    retained = await create_backup(database, SCHEMA_REVISION)
    expected = (retained / "zeek.db").read_bytes()
    newer = await create_backup(database, SCHEMA_REVISION)
    if damage == "missing":
        (newer / "zeek.db").unlink()
    elif damage == "checksum":
        (newer / "zeek.db").write_bytes(b"Incomplete transfer")
    else:
        path = newer / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["data_directory"] = str(tmp_path / "another-service")
        path.write_text(json.dumps(manifest), encoding="utf-8")

    prune_backups(database, retain=1)

    assert (retained / "zeek.db").read_bytes() == expected
    assert (newer / "manifest.json").is_file()


async def test_rotation_leaves_an_annotated_backup_intact(tmp_path: Path):
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE inventory (value TEXT)")
        connection.commit()
    annotated = await create_backup(database, SCHEMA_REVISION)
    note = annotated / "restore-notes.txt"
    note.write_text("Restore together with the exported files.", encoding="utf-8")
    latest = await create_backup(database, SCHEMA_REVISION)

    prune_backups(database, retain=1)

    assert note.read_text(encoding="utf-8") == "Restore together with the exported files."
    assert (annotated / "zeek.db").is_file()
    assert (latest / "zeek.db").is_file()


async def test_service_can_run_while_backup_io_is_pending_and_owns_it_through_shutdown(
    tmp_path: Path, monkeypatch
):
    settings = AppSettings(data_dir=tmp_path)
    settings.limits.database_backups = 1
    service = Connections(settings)
    await service.open()
    await service.close()
    older = await create_backup(service.database, SCHEMA_REVISION)
    newer = await create_backup(service.database, SCHEMA_REVISION)
    reading, release = Event(), Event()
    original_open = Path.open

    def slow_open(path, mode="r", *args, **kwargs):
        if path == newer / "zeek.db" and mode == "rb":
            reading.set()
            if not release.wait(10):
                raise TimeoutError("Test did not release the backup reader")
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", slow_open)
    opening = asyncio.create_task(service.open())
    closing = None
    contender = Connections(settings)
    try:
        assert await asyncio.to_thread(reading.wait, 5)
        await asyncio.wait_for(asyncio.shield(opening), 1)
        assert await service.ready()
        closing = asyncio.create_task(service.close())
        await asyncio.sleep(0)
        with pytest.raises(ServiceError) as error:
            await contender.open()
        assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    finally:
        release.set()
        await opening
        if closing is None:
            await service.close()
        else:
            await closing
        await contender.close()
    assert (older / "zeek.db").is_file()
    assert (newer / "zeek.db").is_file()


@pytest.mark.parametrize(
    "manifest",
    [
        [],
        {"schema_version": "zeek.backup/1"},
        {"schema_version": "zeek.backup/1", "created_at": {}},
    ],
)
async def test_malformed_backup_manifest_does_not_block_startup_or_delete_backup(
    tmp_path, manifest
):
    settings = AppSettings(data_dir=tmp_path)
    instance = Connections(settings)
    await instance.open()
    await instance.close()
    valid = await create_backup(tmp_path / "zeek.db", SCHEMA_REVISION)
    directory = tmp_path / "backups" / ("backup_" + "a" * 32)
    directory.mkdir()
    marker = directory / "manifest.json"
    original = json.dumps(manifest)
    marker.write_text(original, encoding="utf-8")
    reopened = Connections(settings)
    try:
        await reopened.open()
        assert await reopened.ready()
    finally:
        await reopened.close()
    assert marker.read_text(encoding="utf-8") == original
    assert (valid / "zeek.db").is_file()
