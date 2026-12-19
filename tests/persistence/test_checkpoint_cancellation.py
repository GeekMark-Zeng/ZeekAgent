"""Cancellation must not strand a native SQLite checkpoint write transaction."""

import asyncio
import sqlite3
import threading

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from sqlalchemy import text

from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings


@pytest.mark.parametrize("operation", ["checkpoint", "writes", "delete"])
async def test_cancelled_checkpoint_commit_releases_database_writer(tmp_path, operation):
    connections = Connections(AppSettings(data_dir=tmp_path, sqlite_busy_timeout_ms=100))
    await connections.open()
    try:
        saver = connections.saver
        entered, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"source": "preserved checkpoint bytes" * 1000}
        config = {"configurable": {"thread_id": "cancellation", "checkpoint_ns": ""}}
        metadata = {"source": "input", "step": -1, "parents": {}}
        if operation != "checkpoint":
            config = await saver.aput(config, checkpoint, metadata, {})

        def delay_commit(statement):
            if statement == "COMMIT":
                loop.call_soon_threadsafe(entered.set)
                release.wait(5)

        await saver.conn.set_trace_callback(delay_commit)
        task = asyncio.create_task(
            saver.aput(config, checkpoint, metadata, {})
            if operation == "checkpoint"
            else saver.aput_writes(config, [("result", "saved" * 1000)], "task")
            if operation == "writes"
            else saver.adelete_thread("cancellation")
        )
        try:
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        await saver.conn.set_trace_callback(None)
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


async def test_failed_native_commit_rolls_back_before_next_writer(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path, sqlite_busy_timeout_ms=100))
    await connections.open()
    try:
        saver = connections.saver

        def deny_commit(action, arg1, *_):
            if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        await saver.conn.set_authorizer(deny_commit)
        config = {"configurable": {"thread_id": "failed", "checkpoint_ns": ""}}
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"source": "not committed" * 1000}
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            await saver.aput(config, checkpoint, {"source": "input", "step": -1, "parents": {}}, {})
        await saver.conn.set_authorizer(None)
        assert not saver.conn.in_transaction
        async with connections.business.transaction() as transaction:
            await transaction.connection.execute(text("CREATE TABLE writer_probe (id INTEGER)"))
        assert await saver.aget_tuple(config) is None
    finally:
        await connections.close()
