"""Notify the owning conversation when the current decision enters or leaves execution."""

from sqlalchemy import select, update

from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import subject_changed
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    inquiries,
    objectives,
    transitions,
    workspace_reports,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.events import EventDraft
from zeekagent.domain.jobs import Job
from zeekagent.domain.serialization import utc_now


async def review_progress(tx: Transaction, job: Job) -> None:
    q = inquiries.c
    row = (
        await tx.connection.execute(
            select(q.id, q.objective_id, q.input_id, inputs.c.input_revision, objectives.c.version)
            .join(objectives, objectives.c.id == q.objective_id)
            .outerjoin(inputs, inputs.c.id == q.input_id)
            .where(q.job_id == job.id)
        )
    ).one_or_none()
    if row is None:
        return
    if row.input_id:
        await tx.append_event(
            EventDraft(
                type="hyper.input.changed",
                payload={
                    "objective_id": row.objective_id,
                    "input_id": row.input_id,
                    "input_revision": row.input_revision,
                    "version": row.version,
                },
            )
        )
    else:
        p = workspace_reports.c
        for report in await tx.connection.execute(
            select(p.id, p.work_item_id, p.run_id, p.generation).where(p.review_id == row.id)
        ):
            await subject_changed(
                tx,
                row.objective_id,
                "workspace_report",
                report.id,
                {
                    "task_id": report.work_item_id,
                    "run_id": report.run_id,
                    "generation": report.generation,
                },
            )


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
