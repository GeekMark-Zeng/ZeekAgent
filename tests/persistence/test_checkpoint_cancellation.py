"""Cancellation must not strand a native SQLite checkpoint write transaction."""

import asyncio

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from sqlalchemy import text

from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings


@pytest.mark.parametrize("operation", ["checkpoint", "writes", "delete"])
async def test_cancelled_checkpoint_commit_releases_database_writer(
    tmp_path, monkeypatch, operation
):
    connections = Connections(AppSettings(data_dir=tmp_path, sqlite_busy_timeout_ms=100))
    await connections.open()
    try:
        saver = connections.saver
        entered, release = asyncio.Event(), asyncio.Event()
        original = saver.conn.commit
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"source": "preserved checkpoint bytes" * 1000}
        config = {"configurable": {"thread_id": "cancellation", "checkpoint_ns": ""}}
        metadata = {"source": "input", "step": -1, "parents": {}}
        if operation != "checkpoint":
            config = await saver.aput(config, checkpoint, metadata, {})

        async def delayed_commit():
            entered.set()
            await release.wait()
            await original()

        monkeypatch.setattr(saver.conn, "commit", delayed_commit)
        task = asyncio.create_task(
            saver.aput(config, checkpoint, metadata, {})
            if operation == "checkpoint"
            else saver.aput_writes(config, [("result", "saved" * 1000)], "task")
            if operation == "writes"
            else saver.adelete_thread("cancellation")
        )
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        async with connections.business.transaction() as transaction:
            await transaction.connection.execute(text("CREATE TABLE writer_probe (id INTEGER)"))
        saved = await saver.aget_tuple(
            {"configurable": {"thread_id": "cancellation", "checkpoint_ns": ""}}
        )
        if operation == "delete":
            assert saved is None
        else:
            assert saved.checkpoint["id"] == checkpoint["id"]
            if operation == "writes":
                assert saved.pending_writes == [("task", "result", "saved" * 1000)]
    finally:
        await connections.close()


async def test_failed_native_commit_rolls_back_before_next_writer(tmp_path, monkeypatch):
    connections = Connections(AppSettings(data_dir=tmp_path, sqlite_busy_timeout_ms=100))
    await connections.open()
    try:
        saver = connections.saver
        original = saver.conn.commit

        async def failed_commit():
            raise OSError("Commit unavailable")

        monkeypatch.setattr(saver.conn, "commit", failed_commit)
        config = {"configurable": {"thread_id": "failed", "checkpoint_ns": ""}}
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"source": "not committed" * 1000}
        with pytest.raises(OSError, match="Commit unavailable"):
            await saver.aput(
                config, checkpoint, {"source": "input", "step": -1, "parents": {}}, {}
            )
        monkeypatch.setattr(saver.conn, "commit", original)
        async with connections.business.transaction() as transaction:
            await transaction.connection.execute(text("CREATE TABLE writer_probe (id INTEGER)"))
        assert await saver.aget_tuple(config) is None
    finally:
        await connections.close()
