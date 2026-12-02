"""Assemble only deliberately published reports and host-confirmed delivery facts for one goal."""

from dataclasses import dataclass

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.contracts.api.coordination import (
    CoordinationMaterial,
    MaterialSource,
    ProcessingPolicy,
    SourceKind,
)
from zeekagent.modules.contracts.api.coordinator_models import FrozenCoordinationModel
from zeekagent.modules.storage.internal.persistence.hyperagent.notice_sources import stage_sources
from zeekagent.modules.storage.internal.persistence.hyperagent.report_sources import (
    current_report_sources,
    newer_report_exists,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    notifications,
    transitions,
    work_items,
    workspace_reports,
)
from zeekagent.modules.storage.internal.persistence.run_access import read_run_model_routes
from zeekagent.modules.storage.internal.persistence.run_tables import runs


@dataclass
class ReviewMaterials:
    goal: CoordinationMaterial
    reports: list[tuple[HyperReportReference, CoordinationMaterial]]

    @property
    def signature(self) -> str:
        parts: list[JsonValue] = [content_digest(self.goal.text)]
        for ref, fact in self.reports:
            parts.append([ref.model_dump(mode="json"), content_digest(fact.text)])
        return content_digest(parts)


def material(
    goal: str, kind: SourceKind, identity: str, version: int, text: str, routes: dict[str, str]
) -> CoordinationMaterial:
    policy = ProcessingPolicy(version, allowed_endpoints=frozenset(routes.items()))
    return CoordinationMaterial(text, (MaterialSource(goal, kind, identity, version, policy),))


async def review_materials(
    conn: AsyncConnection,
    goal: str,
    revision: int,
    frozen_refs: list[HyperReportReference] | None = None,
    review_id: str | None = None,
    *,
    require_all: bool = True,
    resolve_routes: bool = True,
    include_execution: bool = False,
) -> ReviewMaterials:
    u, t = inputs.c, transitions.c
    origin = (
        await conn.execute(
            select(u.id, u.text, u.content_digest, t.coordinator_binding_snapshot)
            .select_from(
                inputs.join(
                    transitions,
                    (t.objective_id == u.objective_id)
                    & (t.cause_ref == u.id)
                    & (t.action == "coordinate_input")
                    & (t.input_revision == u.input_revision),
                )
            )
            .where(u.objective_id == goal, u.input_revision == revision, u.issuer_kind == "user")
        )
    ).one_or_none()
    if (
        not origin
        or not origin.coordinator_binding_snapshot
        or content_digest(origin.text) != origin.content_digest
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The original coordination request is unavailable.",
            409,
            details={"reason": "coordination_source_unavailable"},
        )
    original = FrozenCoordinationModel.model_validate(origin.coordinator_binding_snapshot)
    result = ReviewMaterials(
        material(
            goal, "user_input", origin.id, revision, origin.text, original.coordination_routes
        ),
        [],
    )
    p, w, r = workspace_reports.c, work_items.c, runs.c
    replacement = newer_report_exists()
    reports = (
        current_report_sources()
        .add_columns(
            p.id,
            p.version,
            p.content_digest.label("digest"),
            p.kind,
            p.summary,
            p.allowed_model_routes,
        )
        .where(p.objective_id == goal, w.input_revision == revision)
    )
    if include_execution:
        reports = reports.add_columns(
            r.status.label("run_status"),
            r.snapshot_json["execution_limit"]["permission_level"].as_string().label("permission"),
        )
    if frozen_refs is None:
        selected = ~replacement
        if review_id:
            selected |= p.review_id == review_id
        reports = reports.where(selected)
    else:
        reports = reports.where(
            p.id.in_([ref.id for ref in frozen_refs if ref.kind != "delivery"]),
            (p.kind != "result") | ~replacement,
        )
    route_cache: dict[str, dict[str, str]] = {}

    async def routes(session: str, run: str) -> dict[str, str]:
        if not resolve_routes:
            # Intake freezes identities only. These materials cannot be sent to a model.
            return {}
        if run not in route_cache:
            try:
                route_cache[run] = await read_run_model_routes(conn, session, run)
            except ServiceError as error:
                if error.code != ErrorCode.PERMISSION_DENIED:
                    raise
                route_cache[run] = {}
        return route_cache[run]

    represented = set()
    for row in (await conn.execute(reports)).mappings():
        represented.add(row.run_id)
        ref = HyperReportReference.model_validate(
            {key: row[key] for key in HyperReportReference.model_fields}
        )
        current = await routes(row.session_id, row.run_id)
        allowed = {k: v for k, v in row.allowed_model_routes.items() if current.get(k) == v}
        body = canonical_json(
            {
                "workspace": row.workspace_name,
                "kind": row.kind,
                "report": row.summary,
                **(
                    {
                        "execution": {
                            "run_id": ref.run_id,
                            "generation": ref.generation,
                            "status": row.run_status,
                            "permission_level": row.permission,
                        }
                    }
                    if include_execution
                    else {}
                ),
            }
        )
        result.reports.append(
            (ref, material(goal, "workspace_report", ref.id, ref.version, body, allowed))
        )
    n = notifications.c
    deliveries = stage_sources(current=True).where(
        n.objective_id == goal, n.purpose == "stage_result", n.status.in_(("staged", "included"))
    )
    if frozen_refs is not None:
        deliveries = deliveries.where(
            n.subject_id.in_([ref.id for ref in frozen_refs if ref.kind == "delivery"])
        )
    elif represented:
        deliveries = deliveries.where(r.id.not_in(represented))
    delivery_rows = (
        (await conn.execute(deliveries)).mappings().all()
        if frozen_refs is None or any(ref.kind == "delivery" for ref in frozen_refs)
        else []
    )
    for row in delivery_rows:
        ref = HyperReportReference(
            id=row.subject_id,
            kind="delivery",
            version=row.source_version,
            digest=row.digest,
            workspace_id=row.workspace_id,
            workspace_name=row.workspace_name,
            task_id=row.task_id,
            session_id=row.session_id,
            run_id=row.run_id,
            generation=row.generation,
        )
        fact = canonical_json(
            {
                "workspace": row.workspace_name,
                "kind": "delivery",
                "fact": "The workspace published its final reply.",
            }
        )
        result.reports.append(
            (
                ref,
                material(
                    goal,
                    "workspace_report",
                    ref.id,
                    ref.version,
                    fact,
                    await routes(row.session_id, row.run_id),
                ),
            )
        )
    result.reports.sort(key=lambda pair: (pair[0].task_id, pair[0].id))
    if (
        frozen_refs is not None
        and require_all
        and [ref for ref, _ in result.reports] != frozen_refs
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The workspace report sources changed.",
            409,
            details={"reason": "report_sources_changed"},
        )
    return result
