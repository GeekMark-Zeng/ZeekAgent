"""Cross the SQLite saver format boundary only during verified offline maintenance."""

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from langgraph.checkpoint.base import empty_checkpoint

from zeekagent.config import AppSettings
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.api.connections import Connections
from zeekagent.modules.storage.api.database_schema import DatabaseFormatError


async def test_parallel_writes_replay_in_execution_path_order_after_reopening(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    db = Connections(settings)
    await db.open()
    try:
        head = await db.saver.aput(
            {"configurable": {"thread_id": "parallel", "checkpoint_ns": ""}},
            empty_checkpoint(),
            {"source": "loop", "step": 0, "parents": {}},
            {},
        )
        await db.saver.aput_writes(head, [("text", "second")], "a", "node:2")
        await db.saver.aput_writes(head, [("text", "first")], "z", "node:1")
    finally:
        await db.close()

    reopened = Connections(settings)
    await reopened.open()
    try:
        writes = (await reopened.saver.aget_tuple(head)).pending_writes
        assert writes == [("z", "text", "first"), ("a", "text", "second")]
    finally:
        await reopened.close()


async def test_offline_upgrade_preserves_prior_pending_writes_and_original_database(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    db = Connections(settings)
    await db.open()
    try:
        head = await db.saver.aput(
            {"configurable": {"thread_id": "before", "checkpoint_ns": ""}},
            empty_checkpoint(),
            {"source": "loop", "step": 0, "parents": {}},
            {},
        )
        await db.saver.aput_writes(head, [("text", "retained")], "original")
    finally:
        await db.close()

    database = tmp_path / "zeek.db"
    versions = {
        "langgraph": "1.2.14",
        "langgraph-checkpoint": "4.2.0",
        "langgraph-checkpoint-sqlite": "3.1.1",
    }
    with closing(sqlite3.connect(database)) as source, source:
        source.execute("ALTER TABLE writes DROP COLUMN task_path")
        source.execute("UPDATE zeek_schema_version SET version_num = 'current-25'")
        source.execute(
            "UPDATE zeek_service_meta SET value_json = ? WHERE key = 'framework_versions'",
            (json.dumps(versions),),
        )
    original = database.read_bytes()
    with pytest.raises(DatabaseFormatError) as failure:
        await Connections(settings).open()
    assert failure.value.maintenance_action == "upgrade"
    assert database.read_bytes() == original
    result = await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert (result["source_revision"], result["target_revision"]) == ("current-25", "current-26")
    assert (Path(result["original_directory"]) / "zeek.db").read_bytes() == original
    upgraded = Connections(settings)
    await upgraded.open()
    try:
        writes = (await upgraded.saver.aget_tuple(head)).pending_writes
        assert writes == [("original", "text", "retained")]
    finally:
        await upgraded.close()
