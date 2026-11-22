"""Resolve index-only grants and the live decision without opening any project memory namespace."""

from collections.abc import Awaitable, Callable, Collection, Sequence
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.coordination import CoordinationRoute, UserInputReference
from zeekagent.modules.contracts.api.coordinator_models import CoordinationIndexRoute
from zeekagent.modules.storage.internal.application.jobs import JobLease
from zeekagent.modules.storage.internal.persistence.hyperagent.memory_sources import (
    memory_origins,
    unavailable_experiences,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    inquiries,
    objectives,
    transitions,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.transactions import Database, database_epoch


def routed_origins(routes: Sequence[CoordinationRoute]) -> Select[Any]:
    candidates = memory_origins().subquery()
    grants = func.json_each(candidates.c.policy, "$.routes").table_valued("key", "value")
    return select(candidates).where(
        *[
            select(1)
            .select_from(grants)
            .where(grants.c.key == route.provider_id, grants.c.value == route.endpoint_ref)
            .correlate(candidates)
            .exists()
            for route in routes
        ]
    )


def index_source_changed() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "Coordination memory indexing is not authorized for this source.",
        409,
        details={"reason": "coordination_index_source_changed"},
    )


async def require_index_query(
    conn: AsyncConnection,
    lease: JobLease,
    refs: Sequence[UserInputReference],
    route: CoordinationIndexRoute,
    query: str,
) -> None:
    payload = lease.payload
    goal = payload["objective_id"]
    u, t, q, g, j = inputs.c, transitions.c, inquiries.c, objectives.c, jobs.c
    if lease.job.kind == "hyper_coordination":
        decision = (
            select(t.id)
            .where(
                t.id == payload["transition_id"],
                t.objective_id == g.id,
                t.job_id == j.id,
                t.status == "pending",
            )
            .exists()
        )
    elif lease.job.kind == "hyper_review":
        decision = (
            select(q.id)
            .where(
                q.id == payload["review_id"],
                q.objective_id == g.id,
                q.job_id == j.id,
                q.status == "queued",
            )
            .exists()
        )
    else:
        raise index_source_changed()
    if (
        not refs
        or not await conn.scalar(
            select(g.id)
            .select_from(objectives.join(jobs, j.id == lease.job.id))
            .where(
                g.id == goal,
                g.control_epoch == payload["control_epoch"],
                g.context_epoch == payload["context_epoch"],
                g.input_revision == payload["input_revision"],
                g.intent == "active",
                ~g.review_required,
                j.id == lease.job.id,
                j.worker_token == lease.token,
                j.status == "running",
                decision,
            )
        )
        or await database_epoch(conn) != payload["database_epoch"]
    ):
        raise index_source_changed()
    rows = await conn.execute(
        select(
            u.id,
            u.input_revision,
            u.content_digest,
            u.text,
            t.coordinator_binding_snapshot,
            q.model_snapshot,
        )
        .select_from(
            inputs.outerjoin(
                transitions,
                (t.cause_ref == u.id)
                & (t.objective_id == u.objective_id)
                & (t.input_revision == u.input_revision)
                & (t.action == "coordinate_input"),
            ).outerjoin(
                inquiries,
                (q.input_id == u.id) & (q.objective_id == u.objective_id) & (q.kind == "review"),
            )
        )
        .where(
            u.id.in_([ref.input_id for ref in refs]),
            u.objective_id == goal,
            u.issuer_kind == "user",
            u.issuer_ref == "local_user",
            u.request_epoch == payload["database_epoch"],
        )
    )
    actual = {
        UserInputReference(str(goal), r.id, r.input_revision, r.content_digest): r.text
        for r in rows
        if (r.coordinator_binding_snapshot or r.model_snapshot or {}).get("index_route")
        == route.model_dump(mode="json")
        and content_digest(r.text) == r.content_digest
    }
    if set(refs) != actual.keys() or "\n".join(dict.fromkeys(actual[ref] for ref in refs)) != query:
        raise index_source_changed()


class CoordinationIndexAccess:
    def __init__(
        self,
        database: Database,
        routes: Sequence[CoordinationRoute],
        index: CoordinationIndexRoute,
        embedding_route: CoordinationRoute,
        refresh_workspaces: Callable[[set[str]], Awaitable[None]],
    ) -> None:
        self.database, self.routes, self.index, self.embedding_route = (
            database,
            routes,
            index,
            embedding_route,
        )
        self.refresh_workspaces = refresh_workspaces

    async def sources(
        self,
        *,
        ids: Collection[str] | None = None,
        exclude: Collection[str] = (),
    ) -> tuple[str | None, dict[str, HyperContextSource]]:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            owner, sources = await self._sources(conn, ids, exclude, check_workspace_settings=False)
        workspaces = {s.report.workspace_id for s in sources.values() if s.report}
        if not workspaces:
            return owner, sources
        # Settings files can be edited outside the service. Read only the relevant workspace
        # views, outside the database snapshot, and fence the result in a fresh snapshot.
        await self.refresh_workspaces(workspaces)
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await self._sources(conn, sources.keys(), ())

    async def require_send(
        self,
        lease: JobLease,
        refs: Sequence[UserInputReference],
        query: str,
        sources: dict[str, HyperContextSource],
        *,
        all_required: bool,
    ) -> None:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            await require_index_query(conn, lease, refs, self.index, query)
            _, live = await self._sources(conn, sources.keys(), ())
            if (
                all_required
                and live != sources
                or not any(live.get(k) == v for k, v in sources.items())
            ):
                raise index_source_changed()

    async def _sources(
        self,
        conn: AsyncConnection,
        ids: Collection[str] | None,
        exclude: Collection[str],
        *,
        check_workspace_settings: bool = True,
    ) -> tuple[str | None, dict[str, HyperContextSource]]:
        if ids is not None and not ids:
            return None, {}
        candidates = routed_origins(self.routes).subquery()
        c = candidates.c
        grant = c.policy["index_route"]
        statement = select(candidates).where(
            grant["provider_id"].as_string() == self.index.provider_id,
            grant["endpoint_ref"].as_string() == self.index.endpoint_ref,
        )
        if ids is not None:
            statement = statement.where(c.id.in_(ids))
        if exclude:
            statement = statement.where(c.id.not_in(exclude))
        owner = None
        result = {}
        rows = (await conn.execute(statement)).all()
        denied = await unavailable_experiences(
            conn,
            rows,
            (*self.routes, self.embedding_route),
            for_index=True,
            check_workspace_settings=check_workspace_settings,
        )
        for row in rows:
            digest = row.policy.get("memory_digest")
            if row.id in denied or not digest:
                continue
            owner = row.scope_id
            result[row.id] = HyperContextSource(
                kind="memory",
                resource_id=row.id,
                version=row.version,
                digest=digest,
                policy_revision=row.policy["config_revision"],
                included=True,
                input_id=row.input_id,
                input_revision=row.input_revision,
                input_digest=row.content_digest,
                retrieval_method="semantic",
                report=HyperReportReference.model_validate(row.policy["report"])
                if row.policy.get("report")
                else None,
            )
        return owner, result
