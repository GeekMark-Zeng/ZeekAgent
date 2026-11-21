"""Validate recalled memory against the original instruction, current catalog and route."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.modules.contracts.api.coordination import CoordinationRoute
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    transitions,
)
from zeekagent.modules.storage.internal.persistence.memory_tables import (
    memory_catalog,
    memory_mutations,
    user_identity,
)
from zeekagent.modules.storage.internal.persistence.settings_tables import settings_views
from zeekagent.modules.storage.internal.persistence.tables import service_meta


def memory_origins(*, include_superseded: bool = False) -> Select[Any]:
    m, t, g, u = memory_catalog.c, transitions.c, objectives.c, inputs.c
    pending = exists(
        select(memory_mutations.c.id).where(
            memory_mutations.c.status == "prepared",
            or_(
                memory_mutations.c.memory_id == m.id,
                memory_mutations.c.payload_json["superseded"]["id"].as_string() == m.id,
            ),
        )
    )
    epoch = (
        select(func.json_extract(service_meta.c.value_json, "$"))
        .where(service_meta.c.key == "event_epoch")
        .scalar_subquery()
    )
    return (
        select(
            m.id,
            m.version,
            u.id.label("input_id"),
            u.input_revision,
            u.content_digest,
            t.objective_id,
            t.coordinator_binding_snapshot.label("policy"),
        )
        .select_from(
            memory_catalog.join(
                transitions,
                and_(
                    t.scope_kind == "coordination_memory",
                    t.scope_id == m.id,
                    t.action == "remember_preference",
                ),
            )
            .join(objectives, g.id == t.objective_id)
            .join(
                inputs,
                and_(
                    u.id == t.cause_ref,
                    u.objective_id == g.id,
                    u.input_revision == t.input_revision,
                ),
            )
        )
        .where(
            m.scope == "coordination",
            m.scope_id == user_identity(),
            ~m.deleted,
            ~pending,
            t.status.in_(("active", "superseded")) if include_superseded else t.status == "active",
            ~g.review_required,
            t.database_epoch == epoch,
            u.issuer_kind == "user",
            u.issuer_ref == "local_user",
            u.delivery_state == "coordination_preference",
        )
    )


async def available_memories(
    conn: AsyncConnection,
    sources: Sequence[HyperContextSource],
    route: CoordinationRoute,
    *,
    for_retrieval: bool = False,
) -> set[str]:
    if not sources:
        return set()
    expected = {s.resource_id: s for s in sources}
    query = memory_origins().where(memory_catalog.c.id.in_(expected.keys()))
    if for_retrieval:
        # The settings service materializes the effective user view when recall is assembled.
        # Keep the user's local history readable independently of automatic model retrieval.
        settings = settings_views.c
        query = query.where(
            select(settings.id)
            .where(
                settings.id == "settings-service",
                settings.snapshot_json[("effective", "memory", "retrieval_enabled")]
                .as_boolean()
                .is_(True),
            )
            .exists()
        )
    rows = await conn.execute(query)
    live = set()
    for row in rows:
        source = expected[row.id]
        if (
            row.version == source.version
            and row.input_id == source.input_id
            and row.input_revision == source.input_revision
            and row.content_digest == source.input_digest
            and (row.policy or {}).get("config_revision") == source.policy_revision
            and (row.policy or {}).get("routes", {}).get(route.provider_id) == route.endpoint_ref
        ):
            live.add(row.id)
    return live


async def require_memories(
    conn: AsyncConnection, sources: Sequence[HyperContextSource], route: CoordinationRoute
) -> None:
    if sources and len(await available_memories(conn, sources, route, for_retrieval=True)) != len(
        sources
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "A recalled coordination preference changed.",
            409,
            details={"reason": "coordination_memory_changed"},
        )
