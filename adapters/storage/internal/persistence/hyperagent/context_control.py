"""Advance a goal's context epoch while retaining the original business decisions and controls."""

from sqlalchemy import select, update

from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.adapters.storage.internal.persistence.hyperagent.context_passages import (
    context_unavailable as unavailable,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inquiries,
    objectives,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_context import HyperContextClearReceipt
from zeekagent.domain.hyper_objectives import HyperEpochRequest
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.serialization import utc_now


async def clear_context(
    database: Database, goal: str, body: HyperEpochRequest, key: str, epoch: int
) -> MutationResult:
    async def clear(tx: Transaction) -> MutationResult:
        conn, g, t, q, j = tx.connection, objectives.c, transitions.c, inquiries.c, jobs.c
        state = (
            await conn.execute(
                select(
                    g.version,
                    g.context_epoch,
                    g.control_epoch,
                    g.input_revision,
                    g.intent,
                    g.review_required,
                ).where(g.id == goal)
            )
        ).one_or_none()
        if state is None:
            raise unavailable()
        if state.context_epoch != epoch:
            raise ServiceError(ErrorCode.VERSION_CONFLICT, "The coordination context changed.", 412)
        current = epoch + 1
        version = await tx.update_versioned(
            objectives,
            goal,
            state.version,
            {"context_epoch": current, "updated_at": utc_now().isoformat()},
        )
        restarted = 0
        if state.intent == "active" and not state.review_required:
            pending_plans = (
                select(t.id.label("source"), j.id, j.kind, j.payload_json)
                .select_from(transitions.join(jobs, j.id == t.job_id))
                .where(
                    t.objective_id == goal,
                    t.action == "coordinate_input",
                    t.status == "pending",
                    j.kind == "hyper_coordination",
                    t.input_revision == state.input_revision,
                )
            )
            pending_reviews = (
                select(q.id.label("source"), j.id, j.kind, j.payload_json)
                .select_from(inquiries.join(jobs, j.id == q.job_id))
                .where(q.objective_id == goal, q.status == "queued", j.kind == "hyper_review")
            )
            service = JobService(database)
            for table, query in ((transitions, pending_plans), (inquiries, pending_reviews)):
                active = query.where(
                    j.status.in_(("queued", "running")),
                    j.payload_json["context_epoch"].as_integer() == epoch,
                    j.payload_json["database_epoch"].as_string() == body.database_epoch,
                    j.payload_json["control_epoch"].as_integer() == state.control_epoch,
                    j.payload_json["input_revision"].as_integer() == state.input_revision,
                )
                for row in (await conn.execute(active)).all():
                    await service.request_cancel(tx, row.id)
                    replacement = await service.enqueue_in_transaction(
                        tx,
                        row.kind,
                        {**row.payload_json, "context_epoch": current},
                        recovery_policy="restart",
                    )
                    await conn.execute(
                        update(table)
                        .where(table.c.id == row.source, table.c.job_id == row.id)
                        .values(job_id=replacement.body["job_id"])
                    )
                    restarted += 1
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed", payload={"objective_id": goal, "version": version}
            )
        )
        receipt = HyperContextClearReceipt(
            objective_id=goal, context_epoch=current, restarted_decisions=restarted
        )
        return MutationResult(
            status_code=200, body=receipt.model_dump(mode="json"), headers={"ETag": f'"{current}"'}
        )

    return await database.mutate(
        "POST",
        f"/api/v1/hyperagent/objectives/{goal}/context/clear",
        key,
        body.model_dump(mode="json"),
        clear,
        semantic_headers={"If-Match": f'"{epoch}"'},
        expected_database_epoch=body.database_epoch,
    )
