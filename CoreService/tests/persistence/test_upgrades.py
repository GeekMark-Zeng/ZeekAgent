"""Native ownership locks and real SQLite backup/upgrade behavior."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import insert, select

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.persistence import tables
from zeekagent.persistence.connections import Connections
from zeekagent.persistence.upgrades import create_backup, prune_upgrade_backups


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


async def test_existing_wal_data_is_backed_up_before_application_migration(tmp_path: Path):
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as legacy:
        legacy.execute("PRAGMA journal_mode=WAL")
        legacy.execute("CREATE TABLE preserved (value TEXT)")
        legacy.execute("INSERT INTO preserved VALUES ('existing data')")
        legacy.commit()
        instance = Connections(AppSettings(data_dir=tmp_path))
        await instance.open()
        try:
            backups = list((tmp_path / "backups").glob("backup_*/zeek.db"))
            assert len(backups) == 1
            with closing(sqlite3.connect(backups[0])) as backup:
                assert backup.execute("SELECT value FROM preserved").fetchone() == (
                    "existing data",
                )
                assert (
                    backup.execute(
                        "SELECT name FROM sqlite_master WHERE name='zeek_schema_version'"
                    ).fetchone()
                    is None
                )
            manifest = json.loads((backups[0].parent / "manifest.json").read_text())
            assert manifest["schema_version"] == "zeek.backup/1"
            assert (
                manifest["database_sha256"] == hashlib.sha256(backups[0].read_bytes()).hexdigest()
            )
        finally:
            await instance.close()


async def test_restart_preserves_records_epoch_and_does_not_repeat_the_upgrade(tmp_path: Path):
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


async def test_upgrade_backup_retention_preserves_unrelated_user_files(tmp_path: Path):
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE sample (value INTEGER)")
        connection.commit()
    (tmp_path / "backups" / "user-files").mkdir(parents=True)
    marker = tmp_path / "backups" / "user-files" / "keep.txt"
    marker.write_text("Keep this unrelated file.")
    backups = [await create_backup(database, None) for _ in range(6)]
    prune_upgrade_backups(database, retain=5)
    assert not backups[0].exists()
    assert all(path.exists() for path in backups[1:])
    assert marker.read_text() == "Keep this unrelated file."
