"""Checkpoint storage must share immutable data without losing resume state."""

import asyncio
import base64
import random
import sqlite3
from contextlib import closing
from typing import Annotated, TypedDict

import ormsgpack
import pytest
from langchain_core.messages import HumanMessage
from langgraph.channels import DeltaChannel
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from zeekagent.adapters.storage.internal.persistence import checkpoint_io
from zeekagent.adapters.storage.internal.persistence.checkpoint_codec import (
    decode_payload,
    encode_payload,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_retention import (
    collect_checkpoint_payloads,
    remove_checkpoints,
)
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings


async def test_repeated_images_share_storage_and_round_trip_in_pending_tasks(tmp_path):
    image = (
        "data:image/png;base64,"
        + base64.b64encode(random.Random(42).randbytes(512 * 1024)).decode()
    )
    message = HumanMessage(content=[{"type": "image_url", "image_url": {"url": image}}])
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        saver = connections.saver
        config = {"configurable": {"thread_id": "images", "checkpoint_ns": ""}}
        checkpoints = []
        for step in range(12):
            checkpoint = empty_checkpoint()
            state = {"messages": [message], "step": step}
            checkpoint["channel_values"] = {
                **state,
                "__pregel_tasks": [Send("review", state)],
            }
            config = await saver.aput(
                config, checkpoint, {"source": "loop", "step": step, "parents": {}}, {}
            )
            await saver.aput_writes(config, [("messages", [message])], "review")
            checkpoints.append((config, checkpoint))
        for saved_config, checkpoint in checkpoints:
            saved = await saver.aget_tuple(saved_config)
            assert saved.checkpoint == checkpoint
            assert saved.pending_writes == [("review", "messages", [message])]
        history = {"configurable": {"thread_id": "images", "checkpoint_ns": ""}}
        assert len([entry async for entry in saver.alist(history)]) == 12
        await saver.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert connections.database.stat().st_size < 3 * 1024 * 1024
    finally:
        await connections.close()


@pytest.mark.parametrize(
    "kind,raw",
    [
        ("bytes", bytes(range(256)) * 2048),
        ("unknown", b"\xc1" + random.Random(1).randbytes(5000)),
        (
            "msgpack",
            ormsgpack.packb(
                {
                    "numbers": [None, True, -1, 65536, 3.5],
                    "values": ["long text " * 1000, b"\x00" * 300000],
                }
            ),
        ),
        ("msgpack", ormsgpack.packb(ormsgpack.Ext(42, b"opaque" * 1000))),
        ("msgpack", b"\xc9\xff\xff\xff\xff\x00"),
    ],
    ids=["binary", "unknown", "nested-messagepack", "opaque-extension", "truncated-messagepack"],
)
def test_codec_restores_exact_serializer_bytes_without_instantiating_objects(kind, raw):
    encoded = encode_payload(kind, raw)
    assert decode_payload(encoded.digest, encoded.manifest, encoded.chunks) == (kind, raw)


@pytest.mark.parametrize(
    "field,value",
    [(0, 42), (1, -1), (1, 999999)],
    ids=["invalid-type", "negative-length", "inconsistent-length"],
)
def test_corrupt_payload_headers_are_rejected_without_recovery(field, value):
    encoded = encode_payload("bytes", b"preserved" * 1000)
    manifest = ormsgpack.unpackb(encoded.manifest)
    manifest[field] = value
    with pytest.raises(ValueError):
        decode_payload(encoded.digest, ormsgpack.packb(manifest), encoded.chunks)


async def test_pruning_one_owner_keeps_shared_payloads_and_reclaims_last_reference(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        saver = connections.saver
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"text": "kept exactly " * 10000}
        configs = []
        for thread in ("pruned", "pinned"):
            configs.append(
                await saver.aput(
                    {"configurable": {"thread_id": thread, "checkpoint_ns": ""}},
                    checkpoint,
                    {"source": "loop", "step": 1, "parents": {}},
                    {},
                )
            )
        async with connections.business.transaction() as transaction:
            await remove_checkpoints(transaction.connection, "pruned", {("", checkpoint["id"])})
            await collect_checkpoint_payloads(transaction.connection)
        assert await saver.aget_tuple(configs[0]) is None
        assert (await saver.aget_tuple(configs[1])).checkpoint == checkpoint
        await saver.adelete_thread("pinned")
        async with saver.conn.execute("SELECT COUNT(*) FROM zeek_checkpoint_chunks") as cursor:
            assert (await cursor.fetchone())[0] == 0
    finally:
        await connections.close()


async def test_pending_writes_keep_native_idempotency_and_reserved_channel_replacement(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        saver = connections.saver
        config = await saver.aput(
            {"configurable": {"thread_id": "writes", "checkpoint_ns": ""}},
            empty_checkpoint(),
            {"source": "loop", "step": 1, "parents": {}},
            {},
        )
        await saver.aput_writes(config, [("result", "original" * 1000)], "done")
        await saver.aput_writes(config, [("result", "replacement" * 1000)], "done")
        await saver.aput_writes(config, [("__error__", "old" * 1000)], "failed")
        await saver.aput_writes(config, [("__error__", "new" * 1000)], "failed")
        saved = await saver.aget_tuple(config)
        assert saved.pending_writes == [
            ("done", "result", "original" * 1000),
            ("failed", "__error__", "new" * 1000),
        ]
    finally:
        await connections.close()


async def test_missing_checkpoint_chunk_blocks_resume_instead_of_dropping_state(tmp_path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    try:
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"source": "immutable source" * 1000}
        config = await connections.saver.aput(
            {"configurable": {"thread_id": "damaged", "checkpoint_ns": ""}},
            checkpoint,
            {"source": "loop", "step": 0, "parents": {}},
            {},
        )
        with closing(sqlite3.connect(connections.database)) as database:
            database.execute("DELETE FROM zeek_checkpoint_chunks")
            database.commit()
        with pytest.raises(ValueError, match="missing or corrupt"):
            await connections.saver.aget_tuple(config)
    finally:
        await connections.close()


async def test_native_resume_and_fork_do_not_repeat_completed_effects_after_reopen(tmp_path):
    effects = []
    original = random.Random(2).randbytes(512 * 1024)
    graph = StateGraph(dict)

    def implement(state):
        effects.append("implemented")
        return {**state, "image": original}

    graph.add_node("implement", implement)
    graph.add_node("verify", lambda state: {**state, "verified": state["image"] == original})
    graph.add_edge(START, "implement")
    graph.add_edge("implement", "verify")
    graph.add_edge("verify", END)
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    config = {"configurable": {"thread_id": "resume"}}
    try:
        app = graph.compile(checkpointer=connections.saver, interrupt_before=["verify"])
        await app.ainvoke({"request": "keep original"}, config)
        boundary = (await app.aget_state(config)).config
    finally:
        await connections.close()
    await connections.open()
    try:
        app = graph.compile(checkpointer=connections.saver)
        result = await app.ainvoke(None, config)
        assert result == {"request": "keep original", "image": original, "verified": True}
        assert (await app.ainvoke(None, boundary))["verified"] is True
        assert effects == ["implemented"]
    finally:
        await connections.close()


async def test_read_snapshot_survives_concurrent_retention_of_its_payload(tmp_path, monkeypatch):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    reader = None
    entered, release = asyncio.Event(), asyncio.Event()
    original = checkpoint_io.load_payload
    try:
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"text": "snapshot owned" * 1000}
        config = await connections.saver.aput(
            {"configurable": {"thread_id": "snapshot", "checkpoint_ns": ""}},
            checkpoint,
            {"source": "loop", "step": 0, "parents": {}},
            {},
        )

        async def delayed_load(*args):
            entered.set()
            await release.wait()
            return await original(*args)

        monkeypatch.setattr(checkpoint_io, "load_payload", delayed_load)
        reader = asyncio.create_task(connections.saver.aget_tuple(config))
        await asyncio.wait_for(entered.wait(), 2)
        async with connections.business.transaction() as transaction:
            await remove_checkpoints(transaction.connection, "snapshot", {("", checkpoint["id"])})
            await collect_checkpoint_payloads(transaction.connection)
        release.set()
        assert (await reader).checkpoint == checkpoint
        assert await connections.saver.aget_tuple(config) is None
    finally:
        release.set()
        if reader:
            await asyncio.gather(reader, return_exceptions=True)
        await connections.close()


async def test_delta_channel_history_keeps_native_parent_and_snapshot_semantics(tmp_path):
    class DeltaState(TypedDict):
        values: Annotated[
            list[str],
            DeltaChannel(
                lambda state, batches: state + [value for batch in batches for value in batch],
                snapshot_frequency=2,
            ),
        ]

    graph = StateGraph(DeltaState)
    graph.add_node("append", lambda state: {"values": ["saved" * 1000]})
    graph.add_edge(START, "append")
    graph.add_edge("append", END)
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    config = {"configurable": {"thread_id": "delta"}}
    try:
        app = graph.compile(checkpointer=connections.saver)
        await app.ainvoke({"values": ["first"]}, config)
        result = await app.ainvoke({"values": ["second"]}, config)
        assert result["values"] == ["first", "saved" * 1000, "second", "saved" * 1000]
        assert (await app.aget_state(config)).values == result
    finally:
        await connections.close()
