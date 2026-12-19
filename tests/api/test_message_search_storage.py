"""Search indexes retain semantics without duplicating large message bodies."""

from sqlalchemy import text

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_forks import finish_fork, fork, preview, record
from tests.api.test_resource_lifecycle import finish_delete, remove, seed
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock


async def test_index_storage_does_not_copy_repeated_message_body(app, client):
    session = await seed(client)
    body = "searchable paragraph " * 10_000
    message = await record(app, session["id"], text=body)
    response = await client.get(
        "/api/v1/messages/search", params={"query": "searchable", "session_id": session["id"]}
    )
    assert response.status_code == 200
    hit = response.json()["items"][0]
    assert hit["message"]["id"] == message.id
    assert hit["snippet"] == body[:500]
    async with app.state.connections.business.engine.connect() as connection:
        allocated = await connection.scalar(
            text("SELECT sum(pgsize) FROM dbstat WHERE name LIKE 'zeek_message_search%'")
        )
    assert allocated < len(body.encode()) // 2


async def test_frozen_partial_search_survives_completion_purge_and_vacuum(app, client):
    source = await seed(client)
    partial = await record(app, source["id"], "assistant", "Frozen original wording", "streaming")
    prepared = await preview(client, source["id"], partial)
    await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).update_message(
            transaction,
            partial.id,
            [ContentBlock(type="text", text="Final replacement")],
            "completed",
        )
    await remove(client, source["id"])
    await finish_delete(app)
    async with app.state.connections.business.engine.connect() as connection:
        await connection.exec_driver_sql("VACUUM")
    found = await client.get(
        "/api/v1/messages/search", params={"query": "original", "session_id": child}
    )
    hits = found.json()["items"]
    assert len(hits) == 1
    assert hits[0]["message"]["version"] == partial.version
    assert hits[0]["snippet"] == "Frozen original wording"
    assert (await client.get("/api/v1/messages/search", params={"query": "replacement"})).json()[
        "items"
    ] == []


async def test_search_combines_live_and_sealed_versions_without_stale_or_duplicate_hits(
    app, client
):
    session = await seed(client)
    sealed = await record(app, session["id"], "user", "Durable searchable result")
    partial = await record(app, session["id"], "assistant", "Live searchable draft", "streaming")
    params = {"query": "searchable", "session_id": session["id"]}
    first = (await client.get("/api/v1/messages/search", params=params)).json()["items"]
    assert {hit["message"]["id"] for hit in first} == {sealed.id, partial.id}
    assert len(first) == 2
    async with app.state.connections.business.transaction() as transaction:
        updated = await HistoryService(app.state.connections.business).update_message(
            transaction,
            partial.id,
            [ContentBlock(type="text", text="Searchable revised wording")],
            "streaming",
        )
    second = (await client.get("/api/v1/messages/search", params=params)).json()["items"]
    assert len(second) == 2
    live = next(hit for hit in second if hit["message"]["id"] == partial.id)
    assert live["message"]["version"] == updated.version
    assert live["snippet"] == "Searchable revised wording"
    assert (
        await client.get("/api/v1/messages/search", params={**params, "query": "draft"})
    ).json()["items"] == []
    filtered = (
        await client.get("/api/v1/messages/search", params={**params, "role": "assistant"})
    ).json()["items"]
    assert [hit["message"]["id"] for hit in filtered] == [partial.id]
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).update_message(
            transaction, partial.id, updated.content_blocks, "completed"
        )
    final = (await client.get("/api/v1/messages/search", params=params)).json()["items"]
    assert {hit["message"]["id"] for hit in final} == {sealed.id, partial.id}
    assert len(final) == 2


async def test_replacing_an_unreferenced_indexed_partial_removes_its_search_terms(app, client):
    session = await seed(client)
    partial = await record(app, session["id"], "assistant", "Obsolete wording", "streaming")
    history = HistoryService(app.state.connections.business)
    async with history.database.transaction() as transaction:
        await history.preserve_version(transaction, partial)
        await history.preserve_version(transaction, partial)
    async with history.database.transaction() as transaction:
        final = await history.update_message(
            transaction,
            partial.id,
            [ContentBlock(type="text", text="Replacement wording")],
            "completed",
        )
    assert (await client.get("/api/v1/messages/search", params={"query": "Obsolete"})).json()[
        "items"
    ] == []
    found = (await client.get("/api/v1/messages/search", params={"query": "Replacement"})).json()[
        "items"
    ]
    assert len(found) == 1
    assert found[0]["message"] == final.model_dump(mode="json")
    assert found[0]["snippet"] == "Replacement wording"
    async with history.database.transaction() as transaction:
        await transaction.connection.execute(
            text("INSERT INTO zeek_message_search(zeek_message_search) VALUES ('integrity-check')")
        )
