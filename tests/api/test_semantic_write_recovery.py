"""Old or malformed index cache state cannot bypass data-integrity boundaries."""

import pytest
from sqlalchemy import insert

from tests.api.test_memories import remember
from tests.api.test_semantic_memories import semantic as semantic
from zeekagent.adapters.storage.internal.application.semantic_writes import PREFIX
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.domain.errors import ErrorCode, ServiceError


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
