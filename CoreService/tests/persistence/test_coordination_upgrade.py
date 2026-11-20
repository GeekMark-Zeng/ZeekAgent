"""Exercise the explicit offline upgrade on previously populated local databases."""

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from langgraph.checkpoint.base import empty_checkpoint

from zeekagent.config import AppSettings
from zeekagent.database_cli import main
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.api.database_schema import DatabaseFormatError
from zeekagent.modules.storage.internal.persistence.connections import Connections


async def previous_database(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data")
    previous = Connections(settings)
    await previous.open()
    try:
        await previous.store.aput(("user", "memory"), "prior", {"text": "Before coordination"})
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"evidence": b"verified evidence " * 1024}
        await previous.saver.aput(
            {"configurable": {"thread_id": "historical", "checkpoint_ns": ""}},
            checkpoint,
            {"source": "loop", "step": 1, "parents": {}},
            {},
        )
    finally:
        await previous.close()
    data = settings.data_dir / "zeek.db"
    with closing(sqlite3.connect(data)) as conn:
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'zeek_hyper_*'"
        ).fetchall():
            conn.execute(f'DROP TABLE "{name}"')
        conn.execute("UPDATE zeek_schema_version SET version_num = 'current-11'")
        conn.commit()
        epoch = conn.execute(
            "SELECT value_json FROM zeek_service_meta WHERE key='event_epoch'"
        ).fetchone()[0]
    return settings, data, epoch


async def test_offline_upgrade_retains_original_bytes_epoch_and_memory_and_can_be_retried(
    tmp_path, capsys
):
    settings, data, epoch = await previous_database(tmp_path)
    original = data.read_bytes()
    with pytest.raises(RuntimeError, match="database upgrade"):
        await Connections(settings).open()
    assert data.read_bytes() == original
    command = ["--data-dir", str(settings.data_dir), "upgrade"]
    await asyncio.to_thread(main, command)
    report = json.loads(capsys.readouterr().out)
    assert (report["source_revision"], report["target_revision"]) == ("current-11", "current-12")
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == original
    with closing(sqlite3.connect(data)) as conn:
        assert (
            conn.execute(
                "SELECT value_json FROM zeek_service_meta WHERE key='event_epoch'"
            ).fetchone()[0]
            == epoch
        )
        assert conn.execute("SELECT count(*) FROM zeek_hyper_objectives").fetchone() == (0,)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    await asyncio.to_thread(main, command)
    assert json.loads(capsys.readouterr().out)["changed"] is False
    current = Connections(settings)
    await current.open()
    try:
        saved = await current.saver.aget_tuple({"configurable": {"thread_id": "historical"}})
        assert saved.checkpoint["channel_values"]["evidence"] == b"verified evidence " * 1024
        assert (await current.store.aget(("user", "memory"), "prior")).value == {
            "text": "Before coordination"
        }
        with pytest.raises(ServiceError, match="Stop the service"):
            await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    finally:
        await current.close()


async def test_restoring_a_previous_format_backup_upgrades_only_the_staged_copy(tmp_path):
    settings, data, old_epoch = await previous_database(tmp_path)
    maintenance = DatabaseMaintenance(settings)
    backup = await asyncio.to_thread(maintenance.backup)
    original = (backup / "zeek.db").read_bytes()
    report = await asyncio.to_thread(maintenance.restore, backup)
    assert (report.report.source_revision, report.report.restored_revision) == (
        "current-11",
        "current-12",
    )
    assert (backup / "zeek.db").read_bytes() == original
    assert report.report.event_epoch != json.loads(old_epoch)
    with pytest.raises(ServiceError, match="review"):
        await Connections(settings).open()
    await asyncio.to_thread(maintenance.activate, report.report.restore_id, report.review_digest)
    with closing(sqlite3.connect(data)) as conn:
        assert conn.execute("SELECT count(*) FROM zeek_hyper_inputs").fetchone() == (0,)


async def test_offline_upgrade_rejects_a_logically_inconsistent_checkpoint_copy(tmp_path):
    settings, data, _ = await previous_database(tmp_path)
    with closing(sqlite3.connect(data)) as connection:
        changed = connection.execute("UPDATE zeek_checkpoint_payloads SET refs=refs+1")
        assert changed.rowcount > 0
        connection.commit()
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    original = data.read_bytes()
    with pytest.raises(ValueError, match="Checkpoint reference accounting"):
        await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert data.read_bytes() == original
    assert DatabaseMaintenance(settings).status() is None


async def test_startup_offers_no_migration_for_an_incompatible_framework(tmp_path):
    settings, data, _ = await previous_database(tmp_path)
    with closing(sqlite3.connect(data)) as connection:
        connection.execute(
            "UPDATE zeek_service_meta SET value_json=? WHERE key='framework_versions'",
            (json.dumps({"langgraph": "incompatible"}),),
        )
        connection.commit()
    original = data.read_bytes()
    with pytest.raises(DatabaseFormatError, match="framework") as failure:
        await Connections(settings).open()
    assert failure.value.maintenance_action is None
    assert data.read_bytes() == original
