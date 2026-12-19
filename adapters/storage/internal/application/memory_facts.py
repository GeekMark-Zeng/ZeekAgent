"""Read memory facts only after catalog, journal, identity and suppression checks."""

from collections.abc import Sequence
from typing import Any

from langgraph.store.base import BaseStore, GetOp, Item
from sqlalchemy import Select, false, or_, select
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.storage.internal.application.memory_journal import (
    catalog_scope,
    fingerprint,
    namespace,
)
from zeekagent.adapters.storage.internal.persistence.memory_tables import (
    memory_catalog,
    memory_mutations,
    memory_suppressions,
    user_identity,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.coordination_memories import CoordinationMemory
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.memories import Memory


def _catalog(*, coordination: bool) -> Select[Any]:
    m, p = memory_catalog.c, memory_mutations.c
    visible = (
        (m.scope == "coordination") & (m.scope_id == user_identity())
        if coordination
        else m.scope != "coordination"
    )
    pending = (
        select(p.mutation_kind)
        .where(
            p.status == "prepared",
            or_(p.memory_id == m.id, p.payload_json["superseded"]["id"].as_string() == m.id),
        )
        .correlate(memory_catalog)
        .limit(1)
        .scalar_subquery()
    )
    return select(memory_catalog, pending.label("pending")).where(~m.deleted, visible)


def _ready(row: RowMapping) -> bool:
    if row["pending"] == "delete":
        return False
    if row["pending"] is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The memory has an unfinished Store mutation.",
            503,
            details={"pending_memory_mutation": True},
        )
    return True


def _decode(row: RowMapping, item: Item | None) -> Memory:
    if item is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The authoritative Store item is unavailable.", 503
        )
    if item.key != row["id"] or item.namespace != namespace(row["scope"], row["scope_id"]):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Memory scope requires Store reconciliation.", 409
        )
    value = dict(item.value)
    value["never_forget"] = value.pop("retain_forever", False)
    model = CoordinationMemory if row["scope"] == "coordination" else Memory
    memory = model.model_validate(value)
    if (memory.id, catalog_scope(memory), memory.scope_id, memory.version) != (
        row["id"],
        row["scope"],
        row["scope_id"],
        row["version"],
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Memory identity requires Store reconciliation.", 409
        )
    return memory


class MemoryFactRepository:
    def __init__(self, database: Database, store: BaseStore) -> None:
        self._database, self._store = database, store

    async def get(self, identifier: str, *, coordination: bool = False) -> Memory:
        async with self._database.engine.connect() as connection:
            query = _catalog(coordination=coordination).where(memory_catalog.c.id == identifier)
            row = (await connection.execute(query)).mappings().one_or_none()
        if row is None or not _ready(row):
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Memory not found.", 404)
        try:
            item = await self._store.aget(namespace(row["scope"], row["scope_id"]), identifier)
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The authoritative Store is unavailable.", 503
            ) from error
        memory = _decode(row, item)
        async with self._database.engine.connect() as connection:
            suppression = await connection.scalar(
                select(memory_suppressions.c.id).where(
                    memory_suppressions.c.scope == row["scope"],
                    memory_suppressions.c.scope_id == memory.scope_id,
                    or_(
                        false()
                        if coordination
                        else memory_suppressions.c.content_fingerprint
                        == fingerprint(memory.content),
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

    async def coordination_batch(self, identifiers: Sequence[str]) -> dict[str, CoordinationMemory]:
        """Read one page of user-owned records and apply pending or completed deletions."""
        if not identifiers:
            return {}
        async with self._database.engine.connect() as conn:
            query = _catalog(coordination=True).where(memory_catalog.c.id.in_(identifiers))
            rows = [r for r in (await conn.execute(query)).mappings() if _ready(r)]
        if not rows:
            return {}
        try:
            items = await self._store.abatch(
                GetOp(namespace(row["scope"], row["scope_id"]), row["id"]) for row in rows
            )
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The authoritative Store is unavailable.", 503
            ) from error
        result = {}
        for row, item in zip(rows, items, strict=True):
            memory = _decode(row, item if isinstance(item, Item) else None)
            assert isinstance(memory, CoordinationMemory)
            result[memory.id] = memory
        digests = {fact.source_digest for fact in result.values() if fact.source_digest}
        async with self._database.engine.connect() as conn:
            blocked = set(
                await conn.scalars(
                    select(memory_suppressions.c.source_digest).where(
                        memory_suppressions.c.scope == "coordination",
                        memory_suppressions.c.scope_id == user_identity(),
                        memory_suppressions.c.source_digest.in_(digests),
                    )
                )
            )
        return {key: fact for key, fact in result.items() if fact.source_digest not in blocked}
