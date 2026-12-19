"""Current user plan and participating workspaces for report-driven coordination changes."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.planning_reads import input_decision
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    registered_location,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import selection
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    objectives,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs


async def review_origin(
    conn: AsyncConnection, goal: str, revision: int, *, include_claims: bool = False
) -> RowMapping | None:
    g, u = objectives.c, inputs.c
    config, _ = await selection(conn)
    if not config.can_dispatch:
        return None
    statement = (
        select(u.id, g.requirements_revision)
        .select_from(
            objectives.join(inputs, u.objective_id == g.id)
            .join(transitions, input_decision())
            .join(jobs, jobs.c.id == transitions.c.job_id)
        )
        .where(
            g.id == goal,
            g.intent == "active",
            ~g.review_required,
            g.closure == "open",
            g.input_revision == revision,
            u.input_revision == revision,
            u.issuer_kind == "user",
            u.delivery_state == "proposed",
            jobs.c.status == "succeeded",
        )
    )
    if include_claims:
        statement = statement.add_columns(
            jobs.c.snapshot_json["result"]["plan"]["source_assignments"].label("claims")
        )
    return (await conn.execute(statement)).mappings().first()


def registered_tasks(goal: str, revision: int) -> Select[tuple[Any, ...]]:
    t, w, a = target_resolutions.c, work_items.c, assignments.c
    return (
        select(
            w.id,
            w.version,
            w.control_epoch,
            w.settings_revision,
            w.workspace_id,
            w.session_id,
            w.development_id,
            workspaces.c.location_epoch,
            workspaces.c.display_name.label("workspace_name"),
            t.id.label("target"),
            t.version.label("target_version"),
            t.outcome,
            t.proposal_index,
            a.run_id,
            a.generation,
        )
        .select_from(
            work_items.join(workspaces, workspaces.c.id == w.workspace_id)
            .join(target_resolutions, registered_location())
            .outerjoin(assignments, (a.work_item_id == w.id) & (a.status == "active"))
        )
        .where(
            w.objective_id == goal,
            w.input_revision == revision,
            w.intent == "active",
            w.management_state == "managed",
            t.state == "registered",
            workspaces.c.deleted_at.is_(None),
            workspaces.c.archived_at.is_(None),
        )
    )
