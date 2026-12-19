"""Bind an explicit checkpoint continuation to the user's current control decision."""

from dataclasses import dataclass

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    assignment_in_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    coordination_enabled,
    require_activation,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    plan_edges,
    plan_outcomes,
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
from zeekagent.domain.run_resume import RunResume
from zeekagent.domain.runs import CheckpointRef
from zeekagent.domain.serialization import content_digest, new_id, utc_now

CONTINUE = "continue_checkpoint"
NEXT_CHECKPOINT = (
    select(transitions.c.id)
    .where(
        transitions.c.action == CONTINUE, transitions.c.status == "pending", coordination_enabled()
    )
    .order_by(transitions.c.created_at, transitions.c.id)
    .limit(1)
    .scalar_subquery()
)


@dataclass(frozen=True)
class TaskCheckpoint:
    run: str
    request: RunResume
    boundary: str
    activation_epoch: int


def changed(reason: str) -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "Review the work item and its current checkpoint.",
        409,
        details={"reason": reason},
    )


async def current_checkpoint(conn: AsyncConnection, item: str, epoch: str) -> TaskCheckpoint:
    a, w, g, r = assignments.c, work_items.c, objectives.c, runs.c
    row = (
        await conn.execute(
            select(
                r.id,
                r.version,
                r.generation,
                r.session_id,
                r.snapshot_json["checkpoint_ref"].label("checkpoint"),
                r.snapshot_json["checkpoint_sync"].as_string().label("sync"),
                a.id.label("assignment"),
                a.config_digest,
                a.run_limit_ref,
                a.settings_revision,
                w.control_epoch,
                g.control_epoch.label("parent_epoch"),
                w.input_revision,
            )
            .select_from(
                work_items.join(objectives, g.id == w.objective_id)
                .join(assignments, a.work_item_id == w.id)
                .join(runs, r.id == a.run_id)
                .join(sessions, sessions.c.id == r.session_id)
                .join(workspaces, workspaces.c.id == w.workspace_id)
            )
            .where(
                w.id == item,
                w.management_state == "managed",
                w.intent == "active",
                g.intent == "active",
                current_task_plan(),
                a.status == "active",
                assignment_in_plan(w.input_revision),
                a.settings_revision <= w.settings_revision,
                a.generation == r.generation,
                a.config_digest == r.snapshot_json["config_digest"].as_string(),
                w.session_id == r.session_id,
                w.development_id == r.snapshot_json["development_id"].as_string(),
                r.status.in_(("failed", "cancelled", "paused")),
                sessions.c.workspace_id == w.workspace_id,
                sessions.c.archived_at.is_(None),
                sessions.c.deleted_at.is_(None),
                workspaces.c.archived_at.is_(None),
                workspaces.c.deleted_at.is_(None),
                ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
                ~stale_execution_input(),
            )
        )
    ).one_or_none()
    if row is None:
        raise changed("execution_scope_changed")
    if row.sync != "confirmed" or not row.checkpoint:
        raise changed("checkpoint_unavailable")
    _, limit = await read_run_access(conn, row.session_id, row.id)
    if not limit or limit.id != row.run_limit_ref or limit.work_item_id != item:
        raise changed("run_limit_unverified")
    request = RunResume(
        action="continue",
        expected_version=row.version,
        expected_generation=row.generation,
        checkpoint_ref=CheckpointRef.model_validate(row.checkpoint),
    )
    boundary = content_digest(
        [
            epoch,
            item,
            row.control_epoch,
            row.parent_epoch,
            row.input_revision,
            row.assignment,
            row.config_digest,
            row.settings_revision,
            row.id,
            request.model_dump(mode="json"),
        ]
    )
    return TaskCheckpoint(row.id, request, boundary, await require_activation(conn, pending=True))


async def request_checkpoint(
    tx: Transaction, item: str, goal: str, epoch: str, revision: int, now: str
) -> None:
    live = await current_checkpoint(tx.connection, item, epoch)
    await tx.connection.execute(
        insert(transitions).values(
            id=new_id("hcontrol"),
            objective_id=goal,
            scope_kind="work_item",
            scope_id=item,
            cause_ref=live.boundary,
            action=CONTINUE,
            status="pending",
            input_revision=revision,
            database_epoch=epoch,
            expected_version=live.request.expected_version,
            created_at=now,
            updated_at=now,
        )
    )


class TaskCheckpointJournal:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def resolve(self, conn: AsyncConnection, ticket: str) -> TaskCheckpoint:
        t = transitions.c
        row = (
            await conn.execute(
                select(t.scope_id, t.cause_ref, t.database_epoch).where(
                    t.id == ticket, t.action == CONTINUE, t.status == "pending"
                )
            )
        ).one_or_none()
        if row is None or row.database_epoch != await database_epoch(conn):
            raise changed("control_changed")
        current = await current_checkpoint(conn, row.scope_id, row.database_epoch)
        if current.boundary != row.cause_ref:
            raise changed("control_changed")
        return current

    async def accept(self, tx: Transaction, ticket: str, activation_epoch: int) -> None:
        # The native continuation transaction rolls this receipt back if any final check fails.
        await require_activation(tx.connection, activation_epoch)
        await self.resolve(tx.connection, ticket)
        await tx.connection.execute(
            update(transitions)
            .where(transitions.c.id == ticket)
            .values(
                status="accepted",
                updated_at=utc_now().isoformat(),
                version=transitions.c.version + 1,
            )
        )

    async def hold(self, ticket: str, reason: str) -> None:
        async with self.database.transaction() as tx:
            now = utc_now().isoformat()
            t, g = transitions.c, objectives.c
            row = (
                await tx.connection.execute(
                    update(transitions)
                    .where(t.id == ticket, t.action == CONTINUE, t.status == "pending")
                    .values(status="held", reason=reason, updated_at=now, version=t.version + 1)
                    .returning(t.objective_id, t.scope_id)
                )
            ).one_or_none()
            if row:
                await tx.connection.execute(
                    update(work_items)
                    .where(work_items.c.id == row.scope_id)
                    .values(version=work_items.c.version + 1, updated_at=now)
                )
                version = await tx.connection.scalar(
                    update(objectives)
                    .where(g.id == row.objective_id)
                    .values(version=g.version + 1, updated_at=now)
                    .returning(g.version)
                )
                await tx.append_event(
                    EventDraft(
                        type="hyper.objective.changed",
                        payload={"objective_id": row.objective_id, "version": version},
                    )
                )
