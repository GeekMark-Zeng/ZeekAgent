"""Queue one successor after the old execution and its external work are settled."""

from dataclasses import dataclass

from sqlalchemy import and_, select, update

from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_settings import (
    RESTART,
    conflict,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    activation_epoch,
    coordination_enabled,
    require_activation,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    setting_changes,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import utc_now


@dataclass(frozen=True)
class SettingsRestart:
    ticket: str
    decision: str
    session: str
    development: str
    previous: str
    epoch: str
    activation_epoch: int
    delivery_ticket: str | None = None


t, w, g, a, d = transitions.c, work_items.c, objectives.c, assignments.c, setting_changes.c
_ready = (
    select(
        t.id,
        d.id,
        w.session_id,
        w.development_id,
        runs.c.id,
        t.database_epoch,
        activation_epoch(),
        t.coordinator_binding_snapshot["delivery_ticket"].as_string(),
    )
    .select_from(
        transitions.join(setting_changes, d.id == t.cause_ref)
        .join(work_items, w.id == t.scope_id)
        .join(objectives, g.id == w.objective_id)
        .join(assignments, and_(a.work_item_id == w.id, a.status == "active"))
        .join(runs, runs.c.id == a.run_id)
    )
    .where(
        coordination_enabled(),
        t.action == RESTART,
        t.status == "pending",
        t.scope_kind == "work_item",
        t.objective_id == g.id,
        w.management_state == "managed",
        w.intent == "active",
        g.intent == "active",
        current_task_plan(),
        t.input_revision == w.input_revision,
        t.expected_version == w.settings_revision,
        d.work_item_id == w.id,
        d.settings_revision == w.settings_revision,
        d.decision["control_epoch"].as_integer() == w.control_epoch,
        d.decision["objective_control_epoch"].as_integer() == g.control_epoch,
        d.decision["run_id"].as_string() == runs.c.id,
        d.decision["generation"].as_integer() == runs.c.generation,
        runs.c.generation == a.generation,
        runs.c.session_id == w.session_id,
        runs.c.status.in_(("cancelled", "failed", "succeeded")),
        ~unsettled_work,
    )
)


async def next_settings_restart(database: Database) -> SettingsRestart | None:
    async with database.engine.connect() as conn:
        row = (await conn.execute(_ready.order_by(t.created_at, t.id).limit(1))).one_or_none()
    return SettingsRestart(*row) if row else None


async def accept_settings_restart(tx: Transaction, restart: SettingsRestart) -> None:
    await require_activation(tx.connection, restart.activation_epoch)
    row = (await tx.connection.execute(_ready.where(t.id == restart.ticket))).one_or_none()
    if (
        not row
        or SettingsRestart(*row) != restart
        or await database_epoch(tx.connection) != restart.epoch
    ):
        raise conflict(
            "work_item_control_changed", "The work item changed before the replacement could start."
        )
    await tx.connection.execute(
        update(transitions)
        .where(t.id == restart.ticket)
        .values(status="accepted", version=t.version + 1, updated_at=utc_now().isoformat())
    )


async def hold_settings_restart(database: Database, restart: SettingsRestart, reason: str) -> None:
    async with database.transaction() as tx:
        now = utc_now().isoformat()
        goal = await tx.connection.scalar(
            update(transitions)
            .where(t.id == restart.ticket, t.status == "pending")
            .values(status="held", reason=reason, version=t.version + 1, updated_at=now)
            .returning(t.objective_id)
        )
        if goal:
            version = await tx.connection.scalar(
                update(objectives)
                .where(g.id == goal)
                .values(version=g.version + 1, updated_at=now)
                .returning(g.version)
            )
            await tx.append_event(
                EventDraft(
                    type="hyper.objective.changed",
                    payload={"objective_id": goal, "version": version},
                )
            )
