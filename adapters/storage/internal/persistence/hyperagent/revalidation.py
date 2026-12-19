"""Admit a new native turn only for an affected work item with a current replacement."""

from dataclasses import dataclass

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.context_revisions import next_context_revision
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_routes import (
    dispatch_files,
    restrict_routes,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_extensions import (
    source_in_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    assignment_in_plan,
    source_grant_for,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_images import (
    required_image_types,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_passages import (
    acceptance_notes,
    receiver_passages,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import seats, unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import selection
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_changes import REVALIDATE
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
    source_model_routes,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    objectives,
    plan_edges,
    plan_outcomes,
    requirements,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_access import read_run_access
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_objectives import HyperExecutionPreferences
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.ports.api.coordination import CoordinationInput, ReceiverPassage


@dataclass(frozen=True)
class SourceRevalidation:
    transition: str
    activation_epoch: int
    database_epoch: str
    objective: str
    item: str
    workspace: str
    session: str
    development: str
    previous_run: str
    queued_retry: bool
    source: str
    passages: tuple[ReceiverPassage, ...]
    revision: int
    settings_revision: int
    control_epoch: int
    item_epoch: int
    item_version: int
    mandate: str
    mandate_revision: int
    instruction: str
    routes: dict[str, str]
    requires_tools: bool
    image_types: tuple[str, ...]
    preferences: HyperExecutionPreferences
    blocked_reason: str | None


t, w, a, g = transitions.c, work_items.c, assignments.c, objectives.c
_session_busy = (
    select(runs.c.id)
    .where(
        runs.c.session_id == w.session_id,
        ((runs.c.status == "queued") & (runs.c.id != a.run_id)) | unsettled_work,
    )
    .correlate(work_items, assignments)
    .exists()
)
_authority = inputs.alias("original_run_authority")
_plan_grant = mandates.alias("revalidation_plan_grant")
_prior = target_resolutions.alias("original_run_target")
_eligible = (
    select(
        t.id,
        t.database_epoch,
        g.id.label("objective"),
        w.id.label("item"),
        w.workspace_id,
        w.session_id,
        w.development_id,
        a.run_id,
        runs.c.status,
        inputs.c.id.label("source"),
        inputs.c.input_revision.label("source_revision"),
        inputs.c.text,
        inputs.c.content_digest,
        w.input_revision,
        w.settings_revision,
        w.execution_settings,
        g.control_epoch,
        w.control_epoch.label("item_epoch"),
        w.version.label("item_version"),
        mandates.c.id.label("mandate"),
        mandates.c.version.label("mandate_revision"),
        requirements.c.expected_outcome,
    )
    .select_from(
        transitions.join(work_items, w.id == t.scope_id)
        .join(objectives, g.id == w.objective_id)
        .join(assignments, a.work_item_id == w.id)
        .join(runs, runs.c.id == a.run_id)
        .join(sessions, sessions.c.id == w.session_id)
        .join(workspaces, workspaces.c.id == w.workspace_id)
        .join(requirements, requirements.c.id == w.goal_ref)
        .join(
            mandates,
            mandates.c.id == runs.c.snapshot_json["execution_limit"]["mandate_id"].as_string(),
        )
        .join(_authority, _authority.c.id == mandates.c.issuer_ref)
        .join(
            target_resolutions,
            (target_resolutions.c.work_item_id == w.id)
            & (target_resolutions.c.input_revision == w.input_revision)
            & (target_resolutions.c.objective_id == w.objective_id),
        )
        .join(inputs, inputs.c.id == target_resolutions.c.source_input_id)
        .join(_plan_grant, source_grant_for(inputs, _plan_grant))
    )
    .where(
        t.action == REVALIDATE,
        t.status == "pending",
        t.objective_id == g.id,
        t.input_revision == g.input_revision,
        w.input_revision == g.input_revision,
        w.intent == "active",
        w.management_state == "managed",
        g.intent == "active",
        ~g.review_required,
        w.dispatch_state == "awaiting_revalidation",
        a.status == "active",
        a.generation == runs.c.generation,
        assignment_in_plan(w.input_revision),
        a.settings_revision <= w.settings_revision,
        runs.c.status.in_(("succeeded", "failed"))
        | (
            (runs.c.status == "queued")
            & runs.c.worker_owner.is_(None)
            & runs.c.slot_session_id.is_(None)
            & runs.c.snapshot_json["retry_of_run_id"].as_string().is_not(None)
        ),
        runs.c.session_id == w.session_id,
        w.development_id == runs.c.snapshot_json["development_id"].as_string(),
        sessions.c.workspace_id == w.workspace_id,
        sessions.c.active_run_id.is_(None),
        ~_session_busy,
        sessions.c.archived_at.is_(None),
        sessions.c.deleted_at.is_(None),
        workspaces.c.archived_at.is_(None),
        workspaces.c.deleted_at.is_(None),
        inputs.c.issuer_kind == "user",
        inputs.c.objective_id == g.id,
        inputs.c.request_epoch == t.database_epoch,
        source_in_plan(inputs, w.input_revision),
        _authority.c.issuer_kind == "user",
        _authority.c.request_epoch == t.database_epoch,
        _authority.c.objective_id == g.id,
        mandates.c.revocation_epoch == _authority.c.control_epoch,
        (_authority.c.id == inputs.c.id)
        | select(_prior.c.id)
        .where(
            _prior.c.objective_id == g.id,
            _prior.c.work_item_id == w.id,
            _prior.c.source_input_id == _authority.c.id,
            _prior.c.state == "registered",
            _prior.c.input_revision < w.input_revision,
        )
        .correlate(_authority, objectives, work_items)
        .exists(),
        mandates.c.objective_id == g.id,
        mandates.c.status == "active",
        mandates.c.version == a.mandate_revision,
        ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
        t.cause_ref.startswith("dependency-review:") | stale_execution_input(),
    )
    .order_by(t.created_at, t.id)
    .limit(1)
)


async def candidate(
    connection: AsyncConnection, transition: str | None = None, *, shared_limit: int | None = None
) -> SourceRevalidation | None:
    if not await connection.scalar(
        select(t.id).where(t.action == REVALIDATE, t.status == "pending").limit(1)
    ):
        return None
    config, _ = await selection(connection)
    if not config.can_dispatch:
        return None
    if shared_limit is not None:
        occupied, foreground = await seats(connection)
        if occupied >= config.max_active_work_items or occupied + foreground >= shared_limit:
            return None
    statement = _eligible.where(t.database_epoch == await database_epoch(connection))
    if transition:
        statement = statement.where(t.id == transition)
    row = (await connection.execute(statement)).mappings().first()
    if row is None or content_digest(row.text) != row.content_digest:
        return None
    _, limit = await read_run_access(connection, row.session_id, row.run_id)
    if limit is None or limit.allowed_model_routes is None:
        return None
    files = await dispatch_files(connection, row.item, row.workspace_id, row.source, row.mandate)
    routes = restrict_routes(limit.allowed_model_routes, files.routes)
    if row.mandate != "mandate:" + row.source:
        routes = restrict_routes(
            routes,
            await source_model_routes(connection, "mandate:" + row.source, work_item=row.item),
        )
    blocked_reason = None
    images: tuple[str, ...] = ()
    try:
        images = await required_image_types(connection, row.run_id)
        passages = await receiver_passages(
            connection,
            row.item,
            CoordinationInput(
                row.objective,
                row.source,
                row.source_revision,
                row.text,
                plan_revision=row.input_revision,
            ),
        )
    except ServiceError as error:
        passages = ()
        blocked_reason = str(error.details.get("reason") or error.code.value)
    return SourceRevalidation(
        transition=row.id,
        activation_epoch=config.activation_epoch,
        database_epoch=row.database_epoch,
        objective=row.objective,
        item=row.item,
        workspace=row.workspace_id,
        session=row.session_id,
        development=row.development_id,
        previous_run=row.run_id,
        queued_retry=row.status == "queued",
        source=row.source,
        passages=passages,
        revision=row.input_revision,
        settings_revision=row.settings_revision,
        control_epoch=row.control_epoch,
        item_epoch=row.item_epoch,
        item_version=row.item_version,
        mandate=row.mandate,
        mandate_revision=row.mandate_revision,
        instruction=row.expected_outcome
        + "\nRevalidate this delivery using the current designated inputs."
        + acceptance_notes(passages)
        + files.instructions,
        routes=routes,
        requires_tools=files.requires_tools,
        image_types=images,
        preferences=HyperExecutionPreferences.model_validate(row.execution_settings),
        blocked_reason=blocked_reason,
    )


async def begin_revalidation(tx: Transaction, ticket: SourceRevalidation) -> int:
    if (
        ticket.blocked_reason
        or not ticket.routes
        or await candidate(tx.connection, ticket.transition) != ticket
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The replacement inputs changed before admission.",
            409,
            retryable=True,
        )
    revision = await next_context_revision(tx, ticket.session)
    epoch = (
        await tx.connection.execute(
            update(sessions)
            .where(sessions.c.id == ticket.session)
            .values(
                context_epoch=sessions.c.context_epoch + 1,
                version=sessions.c.version + 1,
                updated_at=utc_now().isoformat(),
            )
            .returning(sessions.c.context_epoch)
        )
    ).scalar_one()
    await tx.append_event(
        EventDraft(
            type="configuration.changed",
            session_id=ticket.session,
            payload={
                "resource_id": ticket.session,
                "resource_kind": "context_epoch",
                "version": revision,
                "config_digest": content_digest([ticket.transition, epoch]),
            },
        )
    )
    return int(epoch)


async def record_revalidation_instruction(tx: Transaction, ticket: SourceRevalidation) -> str:
    now, identity = utc_now().isoformat(), new_id("hinput")
    await tx.connection.execute(
        insert(inputs).values(
            id=identity,
            objective_id=ticket.objective,
            work_item_id=ticket.item,
            parent_input_id=ticket.source,
            client_request_id=ticket.transition,
            request_epoch=ticket.database_epoch,
            accepted_version=ticket.item_version + 1,
            input_revision=ticket.revision,
            issuer_kind="coordinator",
            issuer_ref="hyperagent",
            text=ticket.instruction,
            content_digest=content_digest(ticket.instruction),
            mandate_revision=ticket.mandate_revision,
            control_epoch=ticket.control_epoch,
            delivery_state="delivered",
            created_at=now,
        )
    )
    # A single fresh execution covers every pending source change for this work item and revision.
    await tx.connection.execute(
        update(transitions)
        .where(
            t.scope_id == ticket.item,
            t.action == REVALIDATE,
            t.status == "pending",
            t.input_revision == ticket.revision,
            t.database_epoch == ticket.database_epoch,
        )
        .values(status="accepted", updated_at=now, version=t.version + 1)
    )
    return identity


async def hold_revalidation(database: Database, ticket: SourceRevalidation, reason: str) -> None:
    async with database.transaction() as tx:
        if await candidate(tx.connection, ticket.transition) != ticket:
            return
        now = utc_now().isoformat()
        await tx.connection.execute(
            update(transitions)
            .where(t.id == ticket.transition)
            .values(
                status="held",
                reason=reason,
                version=t.version + 1,
                updated_at=now,
            )
        )
        version = await tx.connection.scalar(
            update(objectives)
            .where(g.id == ticket.objective)
            .values(
                version=g.version + 1,
                updated_at=now,
            )
            .returning(g.version)
        )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed",
                payload={"objective_id": ticket.objective, "version": version},
            )
        )
