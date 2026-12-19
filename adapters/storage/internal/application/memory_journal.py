"""Coordinate Store writes without holding a business transaction across native Store I/O."""

import unicodedata
from typing import Any

from langgraph.store.base import BaseStore
from sqlalchemy import delete, false, insert, or_, select, text, update

from zeekagent.adapters.storage.internal.persistence.memory_tables import (
    memory_catalog,
    memory_mutations,
    memory_suppressions,
)
from zeekagent.adapters.storage.internal.persistence.search import search_tokens
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
)
from zeekagent.domain.coordination_memories import CoordinationMemory
from zeekagent.domain.events import EventDraft
from zeekagent.domain.memories import Memory
from zeekagent.domain.serialization import content_digest, new_id


def namespace(scope: str, scope_id: str) -> tuple[str, str, str]:
    if scope == "coordination":
        return ("users", scope_id, "coordination")
    return ("users" if scope == "user" else "projects", scope_id, "memories")


def catalog_scope(memory: Memory) -> str:
    return "coordination" if isinstance(memory, CoordinationMemory) else memory.scope


def fingerprint(content: str) -> str:
    normalized = " ".join(unicodedata.normalize("NFKC", content).casefold().split())
    return content_digest(normalized)


class MemoryJournal:
    def __init__(self, database: Database, store: BaseStore) -> None:
        self.database = database
        self.store = store

    async def prepare(
        self,
        transaction: Transaction,
        memory: Memory,
        request: dict[str, Any],
        response: MutationResult,
        *,
        method: str,
        path: str,
        key: str | None = None,
        base_version: int | None = None,
        deleting: bool = False,
        superseded: Memory | None = None,
    ) -> str:
        identifier = new_id("memory_mutation")
        scope = catalog_scope(memory)
        await transaction.connection.execute(
            insert(memory_mutations).values(
                id=identifier,
                memory_id=memory.id,
                namespace_json=namespace(scope, memory.scope_id),
                mutation_kind="delete" if deleting else "replace" if superseded else "put",
                payload_json=(
                    {
                        "memory": memory.model_dump(mode="json"),
                        "superseded": superseded.model_dump(mode="json"),
                    }
                    if superseded
                    else memory.model_dump(mode="json")
                ),
                status="prepared",
                base_version=base_version,
                response_json=response.model_dump(mode="json"),
                request_json=request,
                method=method,
                path=path,
                idempotency_key=key,
            )
        )
        withdrawn = memory if deleting else superseded
        if isinstance(withdrawn, CoordinationMemory) and withdrawn.basis.report is not None:
            previous = fingerprint(withdrawn.content)
            await transaction.connection.execute(
                insert(memory_suppressions).values(
                    id=new_id("suppression"),
                    scope=scope,
                    scope_id=memory.scope_id,
                    source_digest=content_digest({"forgotten_lesson": previous}),
                    content_fingerprint=previous,
                )
            )
        if deleting:
            await transaction.connection.execute(
                insert(memory_suppressions).values(
                    id=new_id("suppression"),
                    scope=scope,
                    scope_id=memory.scope_id,
                    source_digest=memory.source_digest,
                    content_fingerprint=fingerprint(memory.content),
                )
            )
            for source_id in dict.fromkeys([memory.id, *memory.source_ids]):
                await transaction.connection.execute(
                    insert(memory_suppressions).values(
                        id=new_id("suppression"),
                        scope=scope,
                        scope_id=memory.scope_id,
                        source_digest=content_digest({"deleted_source": source_id}),
                        content_fingerprint=fingerprint(memory.content),
                    )
                )
        return identifier

    async def recover(self) -> None:
        async with self.database.engine.connect() as connection:
            rows = (
                (
                    await connection.execute(
                        select(memory_mutations.c.id).where(memory_mutations.c.status == "prepared")
                    )
                )
                .scalars()
                .all()
            )
        for identifier in rows:
            await self.apply(identifier)

    async def apply(self, identifier: str) -> MutationResult:
        async with self.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(memory_mutations).where(memory_mutations.c.id == identifier)
                    )
                )
                .mappings()
                .one()
            )
        result = MutationResult.model_validate(row["response_json"])
        if row["status"] == "completed":
            return result
        replacing = row["mutation_kind"] == "replace"
        model = CoordinationMemory if row["namespace_json"][-1] == "coordination" else Memory
        memory = model.model_validate(
            row["payload_json"]["memory"] if replacing else row["payload_json"]
        )
        superseded = model.model_validate(row["payload_json"]["superseded"]) if replacing else None
        scope = catalog_scope(memory)
        deleting = row["mutation_kind"] == "delete"
        if deleting:
            await self.store.adelete(tuple(row["namespace_json"]), memory.id)
        else:
            value = memory.model_dump(mode="json", exclude={"never_forget"})
            value["retain_forever"] = memory.never_forget
            await self.store.aput(tuple(row["namespace_json"]), memory.id, value, index=False)
            if superseded is not None:
                value = superseded.model_dump(mode="json", exclude={"never_forget"})
                value["retain_forever"] = superseded.never_forget
                await self.store.aput(
                    tuple(row["namespace_json"]), superseded.id, value, index=False
                )

        async def finish(transaction: Transaction) -> MutationResult:
            state = await transaction.connection.scalar(
                select(memory_mutations.c.status).where(memory_mutations.c.id == identifier)
            )
            if state == "completed":
                return result
            if row["base_version"] is None:
                await transaction.connection.execute(
                    insert(memory_catalog).values(
                        id=memory.id,
                        scope=scope,
                        scope_id=memory.scope_id,
                        version=memory.version,
                        deleted=False,
                    )
                )
            else:
                await transaction.update_versioned(
                    memory_catalog, memory.id, row["base_version"], {"deleted": deleting}
                )
            if superseded is not None:
                await transaction.update_versioned(
                    memory_catalog, superseded.id, superseded.version - 1, {"deleted": False}
                )
                await transaction.connection.execute(
                    text("DELETE FROM zeek_memory_search WHERE memory_id = :id"),
                    {"id": superseded.id},
                )
                await transaction.append_event(
                    EventDraft(
                        type="memory.changed",
                        payload={
                            **({"namespace": "coordination"} if scope == "coordination" else {}),
                            "memory_id": superseded.id,
                            "version": superseded.version,
                            "action": "updated",
                        },
                    )
                )
            await transaction.connection.execute(
                text("DELETE FROM zeek_memory_search WHERE memory_id = :id"), {"id": memory.id}
            )
            if not deleting:
                await transaction.connection.execute(
                    text("INSERT INTO zeek_memory_search(memory_id,tokens) VALUES (:id,:tokens)"),
                    {"id": memory.id, "tokens": " ".join(search_tokens(memory.content))},
                )
                # A new explicit write may intentionally restore a previously deleted fact.
                if scope != "coordination" and not row["request_json"].get("automatic", False):
                    await transaction.connection.execute(
                        delete(memory_suppressions).where(
                            memory_suppressions.c.scope == scope,
                            memory_suppressions.c.scope_id == memory.scope_id,
                            or_(
                                memory_suppressions.c.content_fingerprint
                                == fingerprint(memory.content),
                                memory_suppressions.c.source_digest == memory.source_digest
                                if memory.source_digest is not None
                                else false(),
                            ),
                        )
                    )
            await transaction.connection.execute(
                update(memory_mutations)
                .where(memory_mutations.c.id == identifier)
                .values(status="completed", payload_json=None)
            )
            await transaction.append_event(
                EventDraft(
                    type="memory.changed",
                    payload={
                        **({"namespace": "coordination"} if scope == "coordination" else {}),
                        "memory_id": memory.id,
                        "version": memory.version,
                        "action": "deleted"
                        if deleting
                        else ("created" if row["base_version"] is None else "updated"),
                    },
                )
            )
            return result

        if row["idempotency_key"] is not None:
            return await self.database.mutate(
                row["method"], row["path"], row["idempotency_key"], row["request_json"], finish
            )
        async with self.database.transaction() as transaction:
            return await finish(transaction)
