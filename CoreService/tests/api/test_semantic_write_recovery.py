"""Old or malformed index cache state cannot bypass data-integrity boundaries."""

import pytest
from sqlalchemy import insert

from tests.api.test_memories import remember, search
from tests.api.test_semantic_memories import semantic as semantic
from zeekagent.application.semantic_writes import PREFIX
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.persistence.tables import service_meta


async def test_unfenced_legacy_cache_is_rebuilt_in_the_new_format_before_search(semantic):
    app, client, calls, *_ = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    provider = await app.state.memories.semantic.selected()
    legacy = content_digest(
        {
            "provider_id": provider.id,
            "profile": provider.definition.embedding_profile.model_dump(mode="json"),
        }
    )
    await app.state.connections.store.aput(
        ("zeek_memory_index", legacy, memory["scope"], memory["scope_id"]),
        memory["id"],
        {
            "content": memory["content"],
            "source_id": memory["id"],
            "source_version": memory["version"],
            "source_digest": content_digest(memory["content"]),
        },
        index=False,
    )
    response = await search(client, "feline", mode="semantic")
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["memory"]["id"] == memory["id"]
    assert [item["input"] for item in calls] == [["Prefer cats"], ["feline"]]


async def test_corrupted_index_recovery_metadata_cannot_delete_authoritative_memory(semantic):
    app, client, _, *_ = semantic
    memory = (await remember(client, content="Prefer cats")).json()
    async with app.state.connections.business.transaction() as transaction:
        await transaction.connection.execute(
            insert(service_meta).values(
                key=PREFIX + "corrupted",
                value_json={
                    "namespace": ["users", memory["scope_id"], "memories"],
                    "key": memory["id"],
                    "token": "invalid",
                },
            )
        )
    with pytest.raises(ServiceError) as invalid:
        await app.state.memories.prune_semantic_projections()
    assert invalid.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert (await client.get(f"/api/v1/memories/{memory['id']}")).json() == memory
