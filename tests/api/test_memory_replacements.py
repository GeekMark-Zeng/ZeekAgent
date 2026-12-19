"""Replacement facts preserve history and recover both Store records as one publication."""

import pytest

from tests.api.test_memories import app as app
from tests.api.test_memories import client as client
from tests.api.test_memories import remember, search
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.memories import Memory
from zeekagent.domain.memory_extraction import ExtractedFact


async def replace(app, old, *, job="replacement"):
    return await app.state.memories.create_extracted(
        ExtractedFact(
            content="Prefer Rust",
            category="preference",
            scope="user",
            confidence=0.95,
            source_ids=["new-message"],
            supersedes=old.id,
        ),
        workspace_id=None,
        source_digest="new-source",
        source_ids=["new-message"],
        job_id=job,
        replacement=old,
    )


async def test_replacement_keeps_old_fact_and_only_new_fact_is_searchable(app, client):
    old = Memory.model_validate((await remember(client, never_forget=True)).json())
    identifier = await replace(app, old)
    new = (await client.get(f"/api/v1/memories/{identifier}")).json()
    history = (await client.get(f"/api/v1/memories/{old.id}")).json()
    assert new["supersedes"] == old.id and new["content"] == "Prefer Rust"
    assert history["content"] == old.content and history["never_forget"] is True
    assert history["status"] == "superseded" and history["version"] == 2
    assert (await search(client, "Python", mode="keyword")).json()["items"] == []
    assert (await search(client, "Rust", mode="keyword")).json()["items"][0]["memory"][
        "id"
    ] == identifier
    assert await replace(app, old) == identifier
    assert (await client.get(f"/api/v1/memories/{old.id}")).json() == history


@pytest.mark.parametrize("action", ["edit", "delete"])
async def test_stale_candidate_cannot_overwrite_a_later_manual_decision(app, client, action):
    old = Memory.model_validate((await remember(client)).json())
    path = f"/api/v1/memories/{old.id}"
    if action == "edit":
        response = await client.patch(
            path, json={"content": "Prefer Go"}, headers={"If-Match": '"1"'}
        )
        assert response.status_code == 200
    else:
        assert (await client.delete(path, headers={"If-Match": '"1"'})).status_code == 204
    with pytest.raises(ServiceError) as stale:
        await replace(app, old)
    assert stale.value.code == ErrorCode.VERSION_CONFLICT
    assert (await search(client, "Rust", mode="keyword")).json()["items"] == []


async def test_interrupted_second_store_write_recovers_both_fact_versions(app, client, monkeypatch):
    old = Memory.model_validate((await remember(client)).json())
    original = app.state.memories.store.aput
    interrupted = False

    async def fail_second(namespace, key, value, **kwargs):
        nonlocal interrupted
        if key == old.id and not interrupted:
            interrupted = True
            raise OSError("Store write interrupted")
        return await original(namespace, key, value, **kwargs)

    monkeypatch.setattr(app.state.memories.store, "aput", fail_second)
    with pytest.raises(ServiceError) as pending:
        await replace(app, old)
    assert pending.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    identifier = await replace(app, old)
    assert interrupted and identifier != old.id
    assert (await client.get(f"/api/v1/memories/{old.id}")).json()["version"] == 2
    assert (await client.get(f"/api/v1/memories/{identifier}")).json()["supersedes"] == old.id
    records = (await client.get("/api/v1/memories")).json()["items"]
    assert [item["id"] for item in records if item["status"] == "active"] == [identifier]


async def test_replacement_collision_keeps_both_histories_for_explicit_resolution(app, client):
    old = Memory.model_validate((await remember(client)).json())
    duplicate = (await remember(client, content="Prefer Rust", key="duplicate")).json()
    with pytest.raises(ServiceError) as conflict:
        await replace(app, old)
    assert conflict.value.code == ErrorCode.VERSION_CONFLICT
    assert (await client.get(f"/api/v1/memories/{old.id}")).json()["status"] == "active"
    assert (await client.get(f"/api/v1/memories/{duplicate['id']}")).json() == duplicate
