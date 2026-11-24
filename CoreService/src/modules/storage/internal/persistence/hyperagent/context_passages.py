"""Resolve a page of grounded text for one input in the final request of a recorded plan."""

from sqlalchemy import ColumnElement, func, select, true
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_context import HyperContextInputPassages, HyperContextPassage
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.storage.internal.persistence.hyperagent.context_tables import (
    context_decisions,
    context_sources,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.delivery_reporting import (
    reporting_records,
    work_from_record,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import inputs, transitions
from zeekagent.modules.storage.internal.persistence.job_tables import jobs


def context_unavailable() -> ServiceError:
    return ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination context not found.", 404)


def has_published_window() -> ColumnElement[bool]:
    """The last successful attempt can describe only its own receipt, model and endpoint."""
    d, j, t = context_decisions.c, jobs.c, transitions.c
    endpoints = func.json_each(t.coordinator_binding_snapshot, "$.routes").table_valued(
        "key", "value"
    )
    alternatives = func.json_each(t.coordinator_binding_snapshot, "$.fallbacks").table_valued(
        "value"
    )
    routes = func.json_each(alternatives.c.value, "$.routes").table_valued("key", "value")
    primary = (
        (t.coordinator_binding_snapshot["provider_id"].as_string() == d.provider_id)
        & (t.coordinator_binding_snapshot["model_ref"].as_string() == d.model_ref)
        & select(endpoints.c.key)
        .where(endpoints.c.key == d.provider_id, endpoints.c.value == d.endpoint_ref)
        .correlate(transitions, context_decisions)
        .exists()
    )
    accepted_fallback = (
        select(alternatives.c.value)
        .select_from(alternatives.join(routes, true()))
        .where(
            func.json_extract(alternatives.c.value, "$.model_ref") == d.model_ref,
            func.json_extract(alternatives.c.value, "$.provider_id") == d.provider_id,
            routes.c.key == d.provider_id,
            routes.c.value == d.endpoint_ref,
        )
        .correlate(transitions, context_decisions)
        .exists()
    )
    result = j.snapshot_json
    fallback = (
        (func.json_extract(result, "$.result.fallback.model_ref") == d.model_ref)
        & (func.json_extract(result, "$.result.fallback.provider_id") == d.provider_id)
        & (func.json_extract(result, "$.result.fallback.endpoint_ref") == d.endpoint_ref)
        & accepted_fallback
    )
    return (
        select(j.id)
        .select_from(jobs.join(transitions, t.id == j.payload_json["transition_id"].as_string()))
        .where(
            d.kind == "planning",
            j.id == d.job_id,
            j.kind == "hyper_coordination",
            j.status == "succeeded",
            j.attempts == d.attempt,
            func.json_type(result, "$.result.history_window") == "object",
            func.json_type(result, "$.result.plan") == "object",
            func.json_extract(result, "$.result.objective_id") == d.objective_id,
            func.json_extract(result, "$.result.input_revision") == d.input_revision,
            func.json_extract(result, "$.result.model_ref") == d.model_ref,
            func.json_extract(result, "$.result.history_window.context_epoch") == d.context_epoch,
            func.json_extract(result, "$.result.history_window.database_epoch")
            == j.payload_json["database_epoch"].as_string(),
            primary | fallback,
        )
        .correlate(context_decisions)
        .exists()
    )


async def input_passages(
    conn: AsyncConnection, goal: str, receipt: str, source: str, limit: int, after: str | None
) -> HyperContextInputPassages:
    d, s, j, i = context_decisions.c, context_sources.c, jobs.c, inputs.c
    parts = func.json_each(j.snapshot_json, "$.result.history_window.sources").table_valued(
        "key", "value"
    )
    reference = s.reference
    row = (
        await conn.execute(
            select(
                i.text,
                i.input_revision,
                i.content_digest,
                d.job_id,
                parts.c.key.label("position"),
                func.json_extract(parts.c.value, "$.projection_digest").label("projection"),
                (d.input_revision == i.input_revision).label("latest"),
                func.json_extract(
                    j.snapshot_json, "$.result.history_window.latest_sent_in_full"
                ).label("full"),
            )
            .select_from(
                context_decisions.join(jobs, j.id == d.job_id)
                .join(context_sources, s.receipt_id == d.id)
                .join(inputs, i.id == reference["input_id"].as_string())
                .join(parts, true())
            )
            .where(
                d.id == receipt,
                d.objective_id == goal,
                has_published_window(),
                i.id == source,
                i.objective_id == goal,
                i.issuer_kind == "user",
                i.request_epoch == j.payload_json["database_epoch"].as_string(),
                reference["kind"].as_string() == "user_input",
                reference["included"].as_boolean().is_(True),
                reference["resource_id"].as_string() == source,
                reference["version"].as_integer() == i.input_revision,
                reference["input_revision"].as_integer() == i.input_revision,
                reference["digest"].as_string() == i.content_digest,
                func.json_extract(parts.c.value, "$.input_id") == source,
                func.json_extract(parts.c.value, "$.input_revision") == i.input_revision,
            )
        )
    ).one_or_none()
    if row is None or content_digest(row.text) != row.content_digest:
        raise context_unavailable()
    reporting = await reporting_records(conn, goal, [source])
    projected = work_from_record(row.text, reporting.get(source))
    if content_digest(projected) != row.projection:
        raise context_unavailable()
    scope = await DirectoryCursor.for_query(
        conn, "planning_passages", canonical_json([goal, receipt, source, row.projection])
    )
    start_at = int(scope.after(after)) + 1 if after else 0
    if row.latest and row.full:
        return HyperContextInputPassages(
            input_id=source,
            input_revision=row.input_revision,
            mode="full",
            original_differs=projected != row.text,
            items=[HyperContextPassage(start=0, end=len(projected), text=projected)]
            if not start_at
            else [],
        )
    # SQLite enumerates only this input's ranges. The client never receives the entire job snapshot.
    path = f"$.result.history_window.sources[{int(row.position)}].selected_ranges"
    spans = func.json_each(j.snapshot_json, path).table_valued("key", "value")
    page = (
        await conn.execute(
            select(
                spans.c.key,
                func.json_extract(spans.c.value, "$.start"),
                func.json_extract(spans.c.value, "$.end"),
            )
            .select_from(jobs.join(spans, true()))
            .where(j.id == row.job_id, spans.c.key >= start_at)
            .order_by(spans.c.key)
            .limit(limit + 1)
        )
    ).all()
    passages = []
    for _, begin, end in page[:limit]:
        if not (type(begin) is int and type(end) is int and 0 <= begin < end <= len(projected)):
            raise context_unavailable()
        passages.append(HyperContextPassage(start=begin, end=end, text=projected[begin:end]))
    return HyperContextInputPassages(
        input_id=source,
        input_revision=row.input_revision,
        mode="excerpts",
        items=passages,
        next_cursor=scope.encode(str(page[limit - 1][0])) if len(page) > limit else None,
    )
