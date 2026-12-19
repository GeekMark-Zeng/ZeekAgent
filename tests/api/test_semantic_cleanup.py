"""Native index maintenance never deletes facts or dispatches embedding requests."""

import asyncio
import json

import pytest
from langgraph.store.sqlite import AsyncSqliteStore

from tests.api.test_memories import remember, search
from tests.api.test_semantic_memories import semantic as semantic
from zeekagent.adapters.engines.langgraph.memory.internal.application.semantic_memory import (
    index_signature,
)
from zeekagent.adapters.storage.internal.application.semantic_cleanup import prune_projections
from zeekagent.domain.serialization import content_digest


async def test_cleanup_waiting_for_a_slow_index_does_not_hold_up_forgetting(semantic, monkeypatch):
    app, client, _, _, _, gate = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    assert (await search(client, "feline")).status_code == 200
    gate["paused"] = True
    running = asyncio.create_task(search(client, "feline"))
    await asyncio.wait_for(gate["entered"].wait(), 5)
    waiting = asyncio.Event()
    service = app.state.memories
    acquire = service.semantic.lock.acquire

    async def observe_wait():
        waiting.set()
        return await acquire()

    monkeypatch.setattr(service.semantic.lock, "acquire", observe_wait)
    cleanup = asyncio.create_task(service.prune_semantic_projections())
    try:
        await asyncio.wait_for(waiting.wait(), 5)
        async with asyncio.timeout(2):
            deleted = await client.delete(
                f"/api/v1/memories/{memory['id']}", headers={"If-Match": '"1"'}
            )
            assert deleted.status_code == 204
    finally:
        gate["release"].set()
        response, removed = await asyncio.gather(running, cleanup)
    assert response.status_code == 200 and response.json()["items"] == []
    assert removed == 1


@pytest.mark.parametrize(
    "change", ["delete", "edit", "supersede", "provider", "disabled", "missing"]
)
async def test_cleanup_removes_obsolete_projections_without_model_requests(semantic, change):
    app, client, calls, path, document, _ = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    assert (await search(client, "feline", mode="semantic")).status_code == 200
    store = app.state.connections.store
    namespace = (await store.alist_namespaces(prefix=("zeek_memory_index",)))[0]
    if change == "delete":
        assert (
            await client.delete(f"/api/v1/memories/{memory['id']}", headers={"If-Match": '"1"'})
        ).status_code == 204
    elif change == "provider":
        document["providers"]["test"]["definition"]["embedding_profile"]["model"] = "replacement"
        path.write_text(json.dumps(document), encoding="utf-8")
    elif change in {"disabled", "missing"}:
        if change == "disabled":
            document["providers"]["test"]["enabled"] = False
        else:
            document["providers"].pop("test")
        path.write_text(json.dumps(document), encoding="utf-8")
    else:
        patch = {"content": "Prefer birds"} if change == "edit" else {"status": "superseded"}
        assert (
            await client.patch(
                f"/api/v1/memories/{memory['id']}", json=patch, headers={"If-Match": '"1"'}
            )
        ).status_code == 200
    before = len(calls)
    assert await app.state.memories.prune_semantic_projections() == 1
    assert await store.asearch(namespace, limit=10) == []
    assert len(calls) == before
    current = await client.get(f"/api/v1/memories/{memory['id']}")
    assert current.status_code == (404 if change == "delete" else 200)
    assert await app.state.memories.prune_semantic_projections() == 0


async def test_cleanup_preserves_valid_entries_and_pages_after_deleted_namespaces(
    semantic, tmp_path
):
    app, client, calls, *_ = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    provider = await app.state.memories.semantic.selected()
    current = ("zeek_memory_index", index_signature(provider), "user", memory["scope_id"])
    async with AsyncSqliteStore.from_conn_string(str(tmp_path / "pagination.db")) as store:
        await store.setup()
        await store.aput(
            current,
            memory["id"],
            {
                "content": memory["content"],
                "source_id": memory["id"],
                "source_version": memory["version"],
                "source_digest": content_digest(memory["content"]),
            },
            index=False,
        )
        await store.aput(current[:2], "malformed-parent", {"content": "cache"}, index=False)
        for index in range(105):
            await store.aput(
                ("zeek_memory_index", f"old-{index:03}", "user", "obsolete"),
                "old",
                {"content": "cache"},
                index=False,
            )
        assert await prune_projections(store, current[1], app.state.memories.get) == 106
        assert await store.alist_namespaces(prefix=("zeek_memory_index",)) == [current]
        assert (await store.aget(current, memory["id"])).value["content"] == "Prefer cats"
    assert calls == []


async def test_deleted_vectors_cannot_reappear_when_a_key_is_recreated_without_embedding(semantic):
    app, client, calls, *_ = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    assert (await search(client, "feline", mode="semantic")).status_code == 200
    store = app.state.connections.store
    namespace = (await store.alist_namespaces(prefix=("zeek_memory_index",)))[0]
    previous = await store.aget(namespace, memory["id"])
    await store.adelete(namespace, memory["id"])
    await store.aput(namespace, memory["id"], previous.value, index=False)
    before = len(calls)
    result = await search(client, "feline", mode="semantic")
    assert result.status_code == 200, result.text
    assert result.json()["items"] == []
    assert len(calls) == before + 1


@pytest.mark.parametrize("semantic", [{"interval": 1}], indirect=True)
async def test_service_maintenance_cleans_deleted_fact_without_a_search_request(semantic):
    app, client, calls, *_ = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    assert (await search(client, "feline", mode="semantic")).status_code == 200
    store = app.state.connections.store
    namespace = (await store.alist_namespaces(prefix=("zeek_memory_index",)))[0]
    assert (
        await client.delete(f"/api/v1/memories/{memory['id']}", headers={"If-Match": '"1"'})
    ).status_code == 204
    before = len(calls)
    async with asyncio.timeout(5):
        while await store.aget(namespace, memory["id"]) is not None:  # noqa: ASYNC110
            await asyncio.sleep(0.02)
    assert len(calls) == before
