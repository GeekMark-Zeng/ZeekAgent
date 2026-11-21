"""Lossless offline migration preserves all logical state and the rollback boundary."""

import asyncio
import json
import random
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.service.internal.application import database_maintenance
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.internal.persistence.connections import Connections
from zeekagent.modules.storage.internal.persistence.database_schema import require_current_database
from zeekagent.modules.storage.internal.persistence.restore_guard import JOURNAL_NAME


@pytest.fixture
async def legacy_database(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data")
    connections = Connections(settings)
    await connections.open()
    try:
        await connections.store.aput(("user", "memory"), "retained", {"text": "Preserve memory"})
    finally:
        await connections.close()
    database = settings.data_dir / "zeek.db"
    with closing(sqlite3.connect(database)) as connection:
        for (name,) in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND "
            "(name LIKE 'checkpoint_%' OR name LIKE 'zeek_checkpoints_%' "
            "OR name LIKE 'zeek_writes_%')"
        ).fetchall():
            connection.execute(f'DROP TRIGGER "{name}"')
        from tests.persistence.test_coordination_upgrade import remove_profile_schema

        remove_profile_schema(connection)
        for name in ("parts", "chunks", "payloads"):
            connection.execute(f"DROP TABLE zeek_checkpoint_{name}")
        for (name,) in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'zeek_hyper_*'"
        ).fetchall():
            connection.execute(f'DROP TABLE "{name}"')
        connection.execute("UPDATE zeek_schema_version SET version_num='current-10'")
        connection.execute("CREATE TABLE unchanged_business (id INTEGER PRIMARY KEY, body BLOB)")
        connection.execute("INSERT INTO unchanged_business VALUES (?, ?)", (7, b"retained secret"))
        connection.commit()
    async with AsyncSqliteSaver.from_conn_string(str(database)) as saver:
        config = {"configurable": {"thread_id": "native", "checkpoint_ns": "child"}}
        content = random.Random(4).randbytes(256 * 1024)
        history = []
        for step in range(8):
            checkpoint = empty_checkpoint()
            checkpoint["channel_values"] = {"source": content, "step": step}
            config = await saver.aput(
                config, checkpoint, {"source": "loop", "step": step, "parents": {}}, {}
            )
            await saver.aput_writes(config, [("result", content)], "already-done")
            history.append(await saver.aget_tuple(config))
    return DatabaseMaintenance(settings), history


async def test_compaction_migrates_without_deleting_history_or_changing_business_state(
    legacy_database,
):
    maintenance, history = legacy_database
    database = maintenance.directory / "zeek.db"
    original = database.read_bytes()
    unopened = Connections(maintenance.settings)
    with pytest.raises(RuntimeError, match="database compact"):
        await unopened.open()
    assert database.read_bytes() == original
    report = await asyncio.to_thread(maintenance.compact)
    assert report["source_revision"] == "current-10"
    assert report["target_revision"] == "current-23"
    with closing(sqlite3.connect(database)) as upgraded:
        assert upgraded.execute("SELECT count(*) FROM zeek_hyper_objectives").fetchone() == (0,)
    assert report["checkpoints"] == report["writes"] == 8
    assert report["compacted_bytes"] < report["source_bytes"] / 2
    rescue = Path(report["original_directory"])
    assert (rescue / "zeek.db").read_bytes() == original
    assert json.loads((rescue / "compaction.json").read_text())["verified_payloads"] >= 8
    reopened = Connections(maintenance.settings)
    await reopened.open()
    try:
        for expected in history:
            assert await reopened.saver.aget_tuple(expected.config) == expected
        assert (await reopened.store.aget(("user", "memory"), "retained")).value == {
            "text": "Preserve memory"
        }
        with closing(sqlite3.connect(database)) as connection:
            assert connection.execute("SELECT * FROM unchanged_business").fetchall() == [
                (7, b"retained secret")
            ]
    finally:
        await reopened.close()


async def test_compaction_rejects_an_open_service(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        with pytest.raises(ServiceError, match="Stop the service"):
            await asyncio.to_thread(DatabaseMaintenance(connections.settings).compact)
        assert not (tmp_path / JOURNAL_NAME).exists()
    finally:
        await connections.close()


async def test_external_write_during_compaction_preserves_the_newer_original(legacy_database):
    maintenance, _ = legacy_database
    database = maintenance.directory / "zeek.db"

    def external_write(phase, count):
        if phase == "vacuum":
            with closing(sqlite3.connect(database)) as connection:
                connection.execute("UPDATE unchanged_business SET body = ?", (b"newer value",))
                connection.commit()

    with pytest.raises(ValueError, match="changed during compaction"):
        await asyncio.to_thread(maintenance.compact, external_write)
    with closing(sqlite3.connect(database)) as connection:
        assert (
            connection.execute("SELECT body FROM unchanged_business").fetchone()[0]
            == b"newer value"
        )
        assert (
            connection.execute("SELECT version_num FROM zeek_schema_version").fetchone()[0]
            == "current-10"
        )
    assert not (maintenance.directory / JOURNAL_NAME).exists()


@pytest.mark.parametrize("action", ["finish", "rollback"])
async def test_interrupted_compaction_uses_existing_guarded_replacement_recovery(
    legacy_database, monkeypatch, action
):
    maintenance, history = legacy_database
    database = maintenance.directory / "zeek.db"
    original = database.read_bytes()
    recover = database_maintenance.recover_files

    def interrupted(*args):
        raise OSError("Replacement interrupted")

    monkeypatch.setattr(database_maintenance, "recover_files", interrupted)
    with pytest.raises(OSError, match="Replacement interrupted"):
        await asyncio.to_thread(maintenance.compact)
    assert (maintenance.directory / JOURNAL_NAME).is_file()
    assert database.read_bytes() == original
    blocked = Connections(maintenance.settings)
    with pytest.raises(ServiceError, match="interrupted"):
        await blocked.open()
    monkeypatch.setattr(database_maintenance, "recover_files", recover)
    await asyncio.to_thread(maintenance.recover, action)
    assert not (maintenance.directory / JOURNAL_NAME).exists()
    if action == "rollback":
        assert database.read_bytes() == original
        require_current_database(database, allow_compaction_source=True)
    else:
        await blocked.open()
        try:
            assert await blocked.saver.aget_tuple(history[-1].config) == history[-1]
        finally:
            await blocked.close()
