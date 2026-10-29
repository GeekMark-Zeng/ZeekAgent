"""Native ownership locks, current schema initialization and explicit SQLite backups."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import insert, select

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.storage.internal.persistence import tables as tables
from zeekagent.modules.storage.internal.persistence.backups import create_backup, prune_backups
from zeekagent.modules.storage.internal.persistence.connections import Connections
from zeekagent.modules.storage.internal.persistence.database_schema import SCHEMA_REVISION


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
