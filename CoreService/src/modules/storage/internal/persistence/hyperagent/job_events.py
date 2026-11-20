"""Notify the owning conversation when the current decision enters or leaves execution."""

from sqlalchemy import select, update

from zeekagent.domain.events import EventDraft
from zeekagent.domain.jobs import Job
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import objectives, transitions
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.transactions import Transaction


async def planning_progress(tx: Transaction, job: Job) -> None:
    decision = (
        await tx.connection.execute(
            select(
                transitions.c.objective_id, transitions.c.cause_ref, transitions.c.input_revision
            )
            .select_from(jobs)
            .join(transitions, transitions.c.id == jobs.c.payload_json["transition_id"].as_string())
            .join(objectives, objectives.c.id == transitions.c.objective_id)
            .where(
                jobs.c.id == job.id,
                transitions.c.job_id == job.id,
                transitions.c.status == "pending",
                objectives.c.input_revision == transitions.c.input_revision,
                objectives.c.intent == "active",
                objectives.c.review_required.is_(False),
            )
        )
    ).one_or_none()
    if decision is None:
        return
    version = await tx.connection.scalar(
        update(objectives)
        .where(objectives.c.id == decision.objective_id)
        .values(version=objectives.c.version + 1, updated_at=utc_now().isoformat())
        .returning(objectives.c.version)
    )
    await tx.append_event(
        EventDraft(
            type="hyper.input.changed",
            payload={
                "objective_id": decision.objective_id,
                "input_id": decision.cause_ref,
                "input_revision": decision.input_revision,
                "version": version,
            },
        )
    )
