"""Project host directory receipts into their original coordination messages."""

from collections.abc import Mapping, Sequence

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_inquiries import NON_PLANNING_STATES
from zeekagent.domain.hyper_workspace_registration import HyperWorkspaceRegistrationState


def directory_objective_status() -> ColumnElement[str | None]:
    """Use the last host result only while the objective has no project planning input."""
    original = inputs.alias("directory_plan_source").c
    local_only = (
        select(original.id)
        .where(
            original.objective_id == objectives.c.id,
            original.input_revision == objectives.c.input_revision,
            original.issuer_kind == "user",
            original.delivery_state.in_(NON_PLANNING_STATES),
        )
        .correlate(objectives)
        .exists()
    )
    messages = inputs.alias("directory_latest_source")
    source = messages.c
    t, j = transitions.c, jobs.c
    status = case(
        (t.action == "decline_workspace", "failed"),
        (j.status == "succeeded", j.snapshot_json["result"]["outcome"].as_string()),
        else_=j.status,
    )
    receipt = (
        # The globally unique message ID bounds the lookup even for a long-running objective.
        # Validate ownership in the projection so SQLite can seek by action and source.
        select(case((t.objective_id == source.objective_id, status)))
        .select_from(transitions.outerjoin(jobs, j.id == t.job_id))
        .where(
            t.cause_ref == source.id,
            t.action.in_(("ensure_workspace", "decline_workspace")),
        )
        .order_by(t.created_at.desc(), t.id.desc())
        .limit(1)
        .correlate(messages)
        .scalar_subquery()
    )
    latest = (
        select(receipt)
        .select_from(messages)
        .where(source.objective_id == objectives.c.id, source.issuer_kind == "user")
        .order_by(source.input_revision.desc())
        .limit(1)
        .correlate(objectives)
        .scalar_subquery()
    )
    return case((local_only, latest))


async def registration_progress(tx: Transaction, job_id: str) -> None:
    row = (
        await tx.connection.execute(
            select(
                inputs.c.id, inputs.c.objective_id, inputs.c.input_revision, objectives.c.version
            )
            .select_from(jobs)
            .join(
                inputs, inputs.c.id == jobs.c.payload_json["request"]["source_input_id"].as_string()
            )
            .join(objectives, objectives.c.id == inputs.c.objective_id)
            .where(jobs.c.id == job_id, jobs.c.kind == "workspace_registration")
        )
    ).one_or_none()
    if row:
        await tx.append_event(
            EventDraft(
                type="hyper.input.changed",
                payload={
                    "objective_id": row.objective_id,
                    "input_id": row.id,
                    "input_revision": row.input_revision,
                    "version": row.version,
                },
            )
        )


async def registration_history(
    connection: AsyncConnection, objective: str, source_ids: Sequence[str]
) -> dict[str, list[HyperWorkspaceRegistrationState]]:
    return await registrations_by_input(connection, dict.fromkeys(source_ids, objective))


async def registrations_by_input(
    connection: AsyncConnection, owners: Mapping[str, str]
) -> dict[str, list[HyperWorkspaceRegistrationState]]:
    if not owners:
        return {}
    t, j = transitions.c, jobs.c
    result = j.snapshot_json["result"]
    rows = await connection.execute(
        select(
            t.cause_ref,
            t.objective_id,
            t.action,
            t.coordinator_binding_snapshot,
            t.job_id,
            j.status,
            func.coalesce(
                result["root_path"].as_string(), j.payload_json["binding"]["requested"].as_string()
            ).label("path"),
            result["workspace_id"].as_string().label("workspace"),
            result["outcome"].as_string().label("outcome"),
            func.json_extract(j.snapshot_json, "$.diagnostics[#-1].message").label("message"),
            func.coalesce(
                func.json_extract(j.snapshot_json, "$.diagnostics[#-1].details.reason"),
                func.json_extract(j.snapshot_json, "$.diagnostics[#-1].code"),
            ).label("reason"),
        )
        .select_from(transitions.outerjoin(jobs, j.id == t.job_id))
        .where(
            t.cause_ref.in_(tuple(owners)),
            t.action.in_(("ensure_workspace", "decline_workspace")),
        )
        .order_by(t.created_at, t.id)
    )
    values: dict[str, list[HyperWorkspaceRegistrationState]] = {}
    for row in rows:
        if row.objective_id != owners[row.cause_ref]:
            continue
        if row.action == "decline_workspace":
            receipt = HyperWorkspaceRegistrationState.model_validate(
                row.coordinator_binding_snapshot
            )
        elif row.status:
            problem = row.status in ("failed", "cancelled", "recovery_required")
            receipt = HyperWorkspaceRegistrationState(
                job_id=row.job_id,
                root_path=row.path,
                status=row.status,
                outcome=row.outcome,
                workspace_id=row.workspace,
                reason=row.reason if problem else None,
                message=row.message if problem else None,
            )
        else:
            continue
        values.setdefault(row.cause_ref, []).append(receipt)
    return values
