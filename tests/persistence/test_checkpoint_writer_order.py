"""Business writes and native checkpoints must share the same writer ordering."""

import asyncio
import sqlite3
from contextlib import aclosing, closing
from contextvars import Context

import pytest
from langgraph.checkpoint.base import empty_checkpoint

from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings


async def test_business_transaction_can_read_while_a_native_checkpoint_waits(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        database, saver = connections.business, connections.saver
        assert database is not None and saver is not None
        config = {"configurable": {"thread_id": "ordered-writes", "checkpoint_ns": ""}}
        checkpoint = empty_checkpoint()
        writer = None
        try:
            async with database.transaction():
                writer = asyncio.create_task(
                    saver.aput(
                        config, checkpoint, {"source": "input", "step": -1, "parents": {}}, {}
                    ),
                    context=Context(),
                )
                await asyncio.sleep(0.1)
                assert await asyncio.wait_for(saver.aget_tuple(config), 1) is None
            saved_config = await asyncio.wait_for(writer, 3)
            retained = await saver.aget_tuple(saved_config)
            assert retained is not None and retained.checkpoint["id"] == checkpoint["id"]
            assert len([item async for item in saver.alist(config)]) == 1
        finally:
            if writer is not None:
                await asyncio.wait_for(asyncio.gather(writer, return_exceptions=True), 3)
    finally:
        await connections.close()


@pytest.mark.parametrize("listing", ["history", "heads"])
async def test_open_checkpoint_listing_keeps_a_stable_view_without_blocking_cleanup(
    tmp_path, listing
):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        saver = connections.saver
        assert saver is not None
        thread = "open-history"
        expected = {}
        for index in range(2):
            config = {"configurable": {"thread_id": thread, "checkpoint_ns": str(index)}}
            point = empty_checkpoint()
            value = f"payload-{index}" * 1000
            point["channel_values"] = {"source": value}
            expected[point["id"]] = value
            saved = await saver.aput(
                config, point, {"source": "loop", "step": index, "parents": {}}, {}
            )
            await saver.aput_writes(saved, [("result", value)], "task")

        scan = (
            saver.alist({"configurable": {"thread_id": thread}})
            if listing == "history"
            else saver.namespace_heads(thread)
        )
        cleanup = None
        try:
            first = await anext(scan)
            cleanup = asyncio.create_task(saver.adelete_thread(thread))
            await asyncio.wait_for(asyncio.shield(cleanup), 1)
            remaining = [point async for point in scan]
        finally:
            await scan.aclose()
            if cleanup is not None:
                await cleanup
        assert len(remaining) == 1
        for item in (first, *remaining):
            value = expected.pop(item.checkpoint["id"])
            assert item.checkpoint["channel_values"] == {"source": value}
            assert item.pending_writes == [("task", "result", value)]
        assert not expected and not [item async for item in saver.alist(None)]
    finally:
        await connections.close()


async def test_cancelled_history_reader_releases_its_wal_snapshot(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        saver = connections.saver
        assert saver is not None
        config = {"configurable": {"thread_id": "cancelled-reader", "checkpoint_ns": ""}}
        metadata = {"source": "input", "step": -1, "parents": {}}
        await saver.aput(config, empty_checkpoint(), metadata, {})
        reading = asyncio.Event()

        async def inspect():
            async with aclosing(saver.alist(config)) as scan:
                await anext(scan)
                reading.set()
                await asyncio.Event().wait()

        reader = asyncio.create_task(inspect())
        try:
            await asyncio.wait_for(reading.wait(), 2)
            await saver.aput(config, empty_checkpoint(), metadata, {})
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader
        with closing(sqlite3.connect(connections.database, timeout=0.5)) as db:
            assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
        async with asyncio.timeout(2):
            assert len([point async for point in saver.alist(config)]) == 2
    finally:
        await connections.close()
