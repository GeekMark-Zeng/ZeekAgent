"""Import authoritative Store facts through the existing durable memory journal."""

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.storage.api.import_history import imported_id
from zeekagent.adapters.storage.api.memory_tables import memory_mutations
from zeekagent.adapters.storage.api.transactions import MutationResult
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.workspace_transfer import WorkspaceBundle, WorkspaceImportPayload


async def import_memories(
    service: MemoryService, payload: WorkspaceImportPayload, bundle: WorkspaceBundle
) -> int:
    if "memories" not in payload.selection:
        return 0
    async with service.lock:
        for original in bundle.memories:
            identifier = imported_id(payload.transfer_id, "memory", original.id)
            async with service.database.transaction() as transaction:
                existing = await transaction.connection.scalar(
                    select(memory_mutations.c.id).where(memory_mutations.c.memory_id == identifier)
                )
                if existing is None:
                    memory = original.model_copy(
                        update={
                            "id": identifier,
                            "version": 1,
                            "scope_id": payload.workspace_id,
                            "updated_at": utc_now(),
                            "source_ids": [payload.archive_id],
                            "supersedes": imported_id(
                                payload.transfer_id, "memory", original.supersedes
                            )
                            if original.supersedes in {item.id for item in bundle.memories}
                            else None,
                        }
                    )
                    existing = await service.journal.prepare(
                        transaction,
                        memory,
                        {"archive_id": payload.archive_id, "source_id": original.id},
                        MutationResult(status_code=201, body=memory.model_dump(mode="json")),
                        method="POST",
                        path="/internal/workspace-memory-imports",
                        key=identifier,
                    )
            await service.journal.apply(existing)
    return len(bundle.memories)
