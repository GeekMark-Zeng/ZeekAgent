"""Memory APIs read native Store facts and recover interrupted cross-connection writes."""

import asyncio

import httpx
import pytest
from sqlalchemy import text

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.application.memory_journal import namespace


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
    ) as client:
        yield client


async def remember(client, content="Prefer Python", key="remember", **fields):
    return await client.post(
        "/api/v1/memories",
        json={"content": content, "category": "preference", **fields},
        headers={"Idempotency-Key": key},
    )


async def search(client, query="Python", **fields):
    return await client.post(
        "/api/v1/memory-search", json={"query": query, "scope": "user", **fields}
    )


async def test_manual_memory_is_authoritative_in_store_and_idempotent(app, client):
    response = await remember(client, never_forget=True)
    assert response.status_code == 201, response.text
    value = response.json()
    assert_design_schema("Memory", value)
    stored = await app.state.connections.store.aget(
        namespace(value["scope"], value["scope_id"]), value["id"]
    )
    assert stored.value["content"] == "Prefer Python"
    assert stored.value["retain_forever"] is True
    assert stored.value["created_at"] == value["created_at"]
    assert (await remember(client, never_forget=True)).json() == value
    assert (await remember(client, content="Different", never_forget=True)).status_code == 409
    loaded = await client.get(response.headers["Location"])
    assert loaded.json() == value
    assert loaded.headers["ETag"] == '"1"'


async def test_memory_scope_derives_from_session_and_search_is_isolated(app, client, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    workspace = (
        await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(project)},
            headers={"Idempotency-Key": "workspace"},
        )
    ).json()
    session = (
        await seed_session(
            client,
            json={"workspace_id": workspace["id"], "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "session"},
        )
    ).json()
    value = (await remember(client, session_id=session["id"])).json()
    assert value["scope"] == "workspace"
    assert value["scope_id"] == workspace["id"]
    assert (await search(client)).json()["items"] == []
    found = (await search(client, scope="workspace", workspace_id=workspace["id"])).json()
    assert found["items"][0]["memory"]["id"] == value["id"]
    assert (await remember(client, key="global", scope="user", session_id=session["id"])).json()[
        "scope"
    ] == "user"
    assert len((await search(client)).json()["items"]) == 1

    user_page = await client.get("/api/v1/memories")
    assert_design_schema("MemoryPage", user_page.json())
    assert [item["scope"] for item in user_page.json()["items"]] == ["user"]
    workspace_page = await client.get("/api/v1/memories", params={"workspace_id": workspace["id"]})
    assert [item["id"] for item in workspace_page.json()["items"]] == [value["id"]]
    assert (
        await client.get("/api/v1/memories", params={"workspace_id": "missing"})
    ).status_code == 404


@pytest.mark.parametrize(
    "content,query",
    [
        ("Use PostgreSQL for durable state", "postgresql"),
        ("\u6570\u636e\u5e93\u4f7f\u7528 SQLite", "\u6570\u636e\u5e93"),
    ],
)
async def test_keywords_support_english_and_cjk(client, content, query):
    memory = (await remember(client, content)).json()
    found = await search(client, query)
    assert_design_schema("MemorySearchResult", found.json())
    assert found.json()["mode"] == "keyword"
    assert [item["memory"]["id"] for item in found.json()["items"]] == [memory["id"]]


async def test_patch_preserves_creation_time_updates_index_and_enforces_cas(client):
    original = (await remember(client)).json()
    path = f"/api/v1/memories/{original['id']}"
    assert (await client.patch(path, json={"content": "Prefer Rust"})).status_code == 428
    patched = await client.patch(path, json={"content": "Prefer Rust"}, headers={"If-Match": '"1"'})
    assert patched.status_code == 200, patched.text
    assert patched.json()["version"] == 2
    assert patched.json()["created_at"] == original["created_at"]
    assert patched.json()["source_digest"] != original["source_digest"]
    assert (await search(client)).json()["items"] == []
    assert (await search(client, "Rust")).json()["items"][0]["memory"]["id"] == original["id"]
    assert (await client.delete(path, headers={"If-Match": '"1"'})).status_code == 412


async def test_inactive_memories_are_not_injected_by_search_even_if_permanent(client):
    memory = (await remember(client, never_forget=True)).json()
    path = f"/api/v1/memories/{memory['id']}"
    response = await client.patch(path, json={"status": "superseded"}, headers={"If-Match": '"1"'})
    assert response.status_code == 200
    assert (await search(client)).json()["items"] == []
    assert (await client.get(path)).json()["never_forget"] is True


@pytest.mark.parametrize("when", ["before", "after"])
async def test_create_recovers_store_failure_without_duplicate_resource(
    app, client, monkeypatch, when
):
    store = app.state.connections.store
    original = store.aput

    async def fail(*args, **kwargs):
        if when == "after":
            await original(*args, **kwargs)
        raise OSError("Simulated interrupted Store write")

    with monkeypatch.context() as patch:
        patch.setattr(store, "aput", fail)
        failed = await remember(client)
        assert failed.status_code == 503
        assert (await search(client)).json()["items"] == []
    resumed = await remember(client)
    assert resumed.status_code == 201, resumed.text
    assert (await remember(client)).json() == resumed.json()
    assert len((await search(client)).json()["items"]) == 1


async def test_failed_delete_immediately_suppresses_duplicates_until_explicit_recreation(
    app, client, monkeypatch
):
    first = (await remember(client)).json()
    second = (await remember(client, key="duplicate")).json()
    store = app.state.connections.store

    async def fail(*args, **kwargs):
        raise OSError("Simulated delete interruption")

    with monkeypatch.context() as patch:
        patch.setattr(store, "adelete", fail)
        response = await client.delete(
            f"/api/v1/memories/{first['id']}", headers={"If-Match": '"1"'}
        )
        assert response.status_code == 503
        assert (await client.get(f"/api/v1/memories/{first['id']}")).status_code == 404
        assert (await client.get(f"/api/v1/memories/{second['id']}")).status_code == 404
        assert (await search(client)).json()["items"] == []
    recreated = await remember(client, key="explicit-recreate")
    assert recreated.status_code == 201
    assert (await client.get(f"/api/v1/memories/{first['id']}")).status_code == 404
    assert (await client.get(recreated.headers["Location"])).status_code == 200


async def test_competing_patch_requests_have_one_cas_winner(client):
    memory = (await remember(client)).json()
    path = f"/api/v1/memories/{memory['id']}"
    replies = await asyncio.gather(
        *(
            client.patch(path, json={"content": content}, headers={"If-Match": '"1"'})
            for content in ["First", "Second"]
        )
    )
    assert sorted(response.status_code for response in replies) == [200, 412]
    assert (await client.get(path)).json()["version"] == 2


async def test_read_does_not_substitute_search_projection_for_missing_store_fact(app, client):
    memory = (await remember(client)).json()
    await app.state.connections.store.adelete(
        namespace(memory["scope"], memory["scope_id"]), memory["id"]
    )
    assert (await client.get(f"/api/v1/memories/{memory['id']}")).status_code == 503
    assert (await search(client)).status_code == 503


async def test_service_restart_replays_memory_intent_and_preserves_user_identity(
    tmp_path, monkeypatch
):
    settings = AppSettings(data_dir=tmp_path)
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            first = (await remember(client, key="first")).json()
            original = app.state.connections.store.aput

            async def fail(*args, **kwargs):
                await original(*args, **kwargs)
                raise OSError("Simulated failure after Store commit")

            with monkeypatch.context() as patch:
                patch.setattr(app.state.connections.store, "aput", fail)
                assert (
                    await remember(client, "Restart recovery", key="restart")
                ).status_code == 503
    restarted = create_app(settings, start_executor=False)
    async with restarted.router.lifespan_context(restarted):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(restarted), base_url="http://127.0.0.1:8765"
        ) as client:
            recovered = await remember(client, "Restart recovery", key="restart")
            assert recovered.status_code == 201
            assert recovered.json()["scope_id"] == first["scope_id"]
            result = await search(client, "Restart")
            assert len(result.json()["items"]) == 1


async def test_semantic_without_index_is_explicitly_unavailable(client):
    assert (await search(client, mode="semantic")).status_code == 503
    assert (
        await client.post("/api/v1/memory-search", json={"query": "text", "scope": "workspace"})
    ).status_code == 422


async def test_missing_source_digest_does_not_suppress_unrelated_memory(app, client):
    memories = [
        (await remember(client, content, key=content)).json() for content in ["First", "Second"]
    ]
    store = app.state.connections.store
    for memory in memories:
        ns = namespace(memory["scope"], memory["scope_id"])
        item = await store.aget(ns, memory["id"])
        await store.aput(ns, memory["id"], {**item.value, "source_digest": None}, index=False)
    deleted = await client.delete(
        f"/api/v1/memories/{memories[0]['id']}", headers={"If-Match": '"1"'}
    )
    assert deleted.status_code == 204
    assert (await client.get(f"/api/v1/memories/{memories[1]['id']}")).status_code == 200


async def test_keyword_index_can_be_rebuilt_from_authoritative_store(app, client):
    memory = (await remember(client)).json()
    async with app.state.connections.business.transaction() as transaction:
        await transaction.connection.execute(text("DELETE FROM zeek_memory_search"))
    assert (await search(client)).json()["items"] == []
    assert await app.state.memories.rebuild_keywords() == 1
    assert (await search(client)).json()["items"][0]["memory"] == memory


async def test_frozen_memory_page_respects_later_explicit_deletion(app, client):
    identifiers = [
        (await remember(client, content, key=content)).json()["id"]
        for content in ["First", "Second"]
    ]
    first = await app.state.memories.list_scope("user", None, limit=1)
    removed = next(identifier for identifier in identifiers if identifier != first.items[0].id)
    assert (
        await client.delete(f"/api/v1/memories/{removed}", headers={"If-Match": '"1"'})
    ).status_code == 204
    next_page = await app.state.memories.list_scope("user", None, limit=1, cursor=first.next_cursor)
    assert next_page.items == []
    assert next_page.snapshot_cursor == first.snapshot_cursor
