"""Business writes and native checkpoints must share the same writer ordering."""

import asyncio
from contextvars import Context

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
