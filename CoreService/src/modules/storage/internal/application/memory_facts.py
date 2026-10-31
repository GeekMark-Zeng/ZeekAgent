"""Read memory facts only after catalog, journal, identity and suppression checks."""

from langgraph.store.base import BaseStore
from sqlalchemy import false, or_, select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.memories import Memory
from zeekagent.modules.storage.internal.application.memory_journal import fingerprint, namespace
from zeekagent.modules.storage.internal.persistence.memory_tables import (
    memory_catalog,
    memory_mutations,
    memory_suppressions,
)
from zeekagent.modules.storage.internal.persistence.transactions import Database


class MemoryFactRepository:
    def __init__(self, database: Database, store: BaseStore) -> None:
        self._database, self._store = database, store

    async def get(self, identifier: str) -> Memory:
        async with self._database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(memory_catalog).where(
                            memory_catalog.c.id == identifier, memory_catalog.c.deleted.is_(False)
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            pending = await connection.scalar(
                select(memory_mutations.c.mutation_kind).where(
                    or_(
                        memory_mutations.c.memory_id == identifier,
                        memory_mutations.c.payload_json["superseded"]["id"].as_string()
                        == identifier,
                    ),
                    memory_mutations.c.status == "prepared",
                )
            )
        if row is None or pending == "delete":
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Memory not found.", 404)
        if pending is not None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The memory has an unfinished Store mutation.",
                503,
                details={"pending_memory_mutation": True},
            )
        try:
            item = await self._store.aget(namespace(row["scope"], row["scope_id"]), identifier)
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The authoritative Store is unavailable.", 503
            ) from error
        if item is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The authoritative Store item is unavailable.",
                503,
            )
        value = dict(item.value)
        value["never_forget"] = value.pop("retain_forever", False)
        memory = Memory.model_validate(value)
        if (memory.id, memory.scope, memory.scope_id, memory.version) != (
            identifier,
            row["scope"],
            row["scope_id"],
            row["version"],
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Memory identity requires Store reconciliation.", 409
            )
        async with self._database.engine.connect() as connection:
            suppression = await connection.scalar(
                select(memory_suppressions.c.id).where(
                    memory_suppressions.c.scope == memory.scope,
                    memory_suppressions.c.scope_id == memory.scope_id,
                    or_(
                        memory_suppressions.c.content_fingerprint == fingerprint(memory.content),
                        memory_suppressions.c.source_digest == memory.source_digest
                        if memory.source_digest is not None
                        else false(),
                    ),
                )
            )
        if suppression is not None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "Memory is suppressed by an explicit deletion.", 404
            )
        return memory
