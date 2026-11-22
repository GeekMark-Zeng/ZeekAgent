"""Validate recalled memory against the original instruction, current catalog and route."""

from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.modules.contracts.api.coordination import CoordinationRoute
from zeekagent.modules.contracts.api.coordinator_models import CoordinationIndexRoute
from zeekagent.modules.storage.internal.persistence.hyperagent.experience_sources import (
    eligible_reports,
    report_routes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    permits_report_index,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    transitions,
    work_items,
    workspace_reports,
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
    report = t.coordinator_binding_snapshot["report"]
    report_id = report["id"].as_string()
    return (
        select(
            m.id,
            m.scope_id,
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
            t.status.in_(("active", "superseded", "proposed"))
            if include_superseded
            else t.status == "active",
            ~g.review_required,
            t.database_epoch == epoch,
            u.issuer_kind == "user",
            u.issuer_ref == "local_user",
            or_(
                and_(report_id.is_(None), u.delivery_state == "coordination_preference"),
                report_id.is_not(None),
            ),
        )
    )


async def unavailable_experiences(
    conn: AsyncConnection,
    origins: Iterable[Row[Any]],
    routes: Sequence[CoordinationRoute],
    *,
    workspace_names: dict[str, str] | None = None,
    for_index: bool = False,
    check_workspace_settings: bool = True,
) -> set[str]:
    proposed = [row for row in origins if row.policy.get("report")]
    if not proposed:
        return set()
    p = workspace_reports.c
    query = eligible_reports().add_columns(
        p.id, p.version, p.content_digest, p.allowed_model_routes
    )
    if for_index and check_workspace_settings:
        settings = settings_views.c
        disabled = (
            select(settings.id)
            .where(
                settings.scope_id == work_items.c.workspace_id,
                settings.snapshot_json[("overrides", "memory", "retrieval_enabled")]
                .as_boolean()
                .is_(False),
            )
            .exists()
        )
        query = query.where(~disabled)
    reports = {
        row.id: row
        for row in await conn.execute(
            query.where(p.id.in_({origin.policy["report"]["id"] for origin in proposed}))
        )
    }
    live_by_run: dict[str, dict[str, str]] = {}
    index_permissions: dict[tuple[str, str], bool] = {}
    unavailable = set()
    for origin in proposed:
        ref = origin.policy["report"]
        source = reports.get(ref["id"])
        if (
            not source
            or source.objective_id != origin.objective_id
            or source.version != ref["version"]
            or source.content_digest != ref["digest"]
            or source.run_id != ref["run_id"]
            or source.generation != ref["generation"]
            or source.task_id != ref["task_id"]
            or source.session_id != ref["session_id"]
            or source.workspace_id != ref["workspace_id"]
        ):
            unavailable.add(origin.id)
            continue
        if source.run_id not in live_by_run:
            live_by_run[source.run_id] = await report_routes(conn, source.session_id, source.run_id)
        if for_index:
            grant = CoordinationIndexRoute.model_validate(origin.policy["index_route"])
            key = (source.run_id, grant.endpoint_ref)
            if key not in index_permissions:
                index_permissions[key] = await permits_report_index(
                    conn, origin.objective_id, origin.input_revision, source.task_id, grant
                )
            if not index_permissions[key]:
                unavailable.add(origin.id)
                continue
        permitted = (
            origin.policy["routes"].items()
            & source.allowed_model_routes.items()
            & live_by_run[source.run_id].items()
        )
        if not permitted or any(
            (route.provider_id, route.endpoint_ref) not in permitted for route in routes
        ):
            unavailable.add(origin.id)
        elif workspace_names is not None:
            workspace_names[origin.id] = source.workspace_name
    return unavailable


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
    rows = (await conn.execute(query)).all()
    semantic = {
        key
        for key, source in expected.items()
        if for_retrieval and source.retrieval_method == "semantic"
    }
    denied = await unavailable_experiences(
        conn, [row for row in rows if row.id not in semantic], [route]
    )
    if semantic:
        denied.update(
            await unavailable_experiences(
                conn, [row for row in rows if row.id in semantic], [route], for_index=True
            )
        )
    live = set()
    for row in rows:
        source = expected[row.id]
        if (
            row.version == source.version
            and row.input_id == source.input_id
            and row.input_revision == source.input_revision
            and row.content_digest == source.input_digest
            and (row.policy or {}).get("config_revision") == source.policy_revision
            and (row.policy.get("memory_digest") or source.digest) == source.digest
            and (row.policy or {}).get("routes", {}).get(route.provider_id) == route.endpoint_ref
            and row.id not in denied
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
