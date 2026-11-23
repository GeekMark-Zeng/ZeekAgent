"""Keep a user's continuation requirement attached to its delivery outcome across revisions."""

from collections import defaultdict

from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.hyper_planning import HyperPlan, HyperProposal
from zeekagent.domain.hyper_task_selection import continuation_positions, resumed_proposals
from zeekagent.modules.contracts.api.target_selection import TargetSelection
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    plan_outcomes,
    requirements,
    target_resolutions,
    transitions,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs

_PREFIX = "original_task:"


async def record(conn: AsyncConnection, requirement: str, decision: RowMapping, now: str) -> None:
    await conn.execute(
        insert(transitions).values(
            id=_PREFIX + requirement,
            objective_id=decision["objective_id"],
            action="require_original_task",
            scope_kind="requirement",
            scope_id=requirement,
            cause_ref=decision["cause_ref"],
            input_revision=decision["input_revision"],
            expected_version=1,
            database_epoch=decision["database_epoch"],
            status="accepted",
            version=1,
            created_at=now,
            updated_at=now,
        )
    )


async def original_plan(conn: AsyncConnection, source: RowMapping) -> HyperPlan:
    t, j = transitions.c, jobs.c
    saved = await conn.scalar(
        select(j.snapshot_json["result"]["plan"])
        .join(transitions, t.job_id == j.id)
        .where(
            t.scope_kind == "objective",
            t.scope_id == source["objective_id"],
            t.cause_ref == source["id"],
            t.action == "coordinate_input",
            t.input_revision == source["input_revision"],
        )
    )
    if saved:
        return HyperPlan.model_validate(saved)
    # Older databases can keep the placement records after a planning job is pruned.
    r = target_resolutions.c
    rows = await conn.execute(
        select(r.outcome, r.workspace_reference)
        .where(
            r.objective_id == source["objective_id"], r.input_revision == source["input_revision"]
        )
        .order_by(r.proposal_index)
    )
    return HyperPlan(
        summary="Saved outcomes", proposals=[HyperProposal(**row) for row in rows.mappings()]
    )


async def unassigned(
    conn: AsyncConnection,
    objective: str,
    policy: TargetSelection,
    *,
    requirement: str | None = None,
) -> set[str]:
    r, n, t = requirements.c, plan_outcomes.c, transitions.c
    query = (
        select(r.id, r.source_input_id, n.proposal_index, t.id.label("receipt"))
        .join(
            plan_outcomes,
            (n.objective_id == r.objective_id)
            & (n.input_revision == r.input_revision)
            & (n.requirement_id == r.id),
        )
        .outerjoin(transitions, t.id == _PREFIX + r.id)
        .where(r.objective_id == objective, r.owner_item_id.is_(None))
    )
    if requirement is not None:
        query = query.where(r.id == requirement)
    held = set()
    remaining: dict[str, dict[int, str]] = defaultdict(dict)
    for row in await conn.execute(query):
        if row.receipt:
            held.add(row.id)
        else:
            remaining[row.source_input_id][row.proposal_index] = row.id
    if remaining:
        i = inputs.c
        sources = await conn.execute(
            select(i.id, i.text, i.input_revision, i.objective_id).where(
                i.objective_id == objective, i.id.in_(remaining)
            )
        )
        for source in sources.mappings():
            if positions := continuation_positions(source["text"]):
                required = resumed_proposals(
                    source["text"],
                    source["input_revision"],
                    await original_plan(conn, source),
                    lambda ref, clause: policy.mentioned(ref, clause, identity=True, alias=True),
                    positions=positions,
                )
                held.update(
                    row for index, row in remaining[source["id"]].items() if index in required
                )
    return held
