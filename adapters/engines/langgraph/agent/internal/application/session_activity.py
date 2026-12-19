"""Stop all session-owned work without hiding unresolved execution or releasing file authority."""

from collections.abc import Awaitable, Callable

from sqlalchemy import select, update

from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.development_repository import finish_development
from zeekagent.adapters.storage.api.jobs import JobService
from zeekagent.adapters.storage.api.lifecycle_admission import deletion_records
from zeekagent.adapters.storage.api.lifecycle_records import Rows, deletion_blockers
from zeekagent.adapters.storage.api.resource_scope import require_session
from zeekagent.adapters.storage.api.run_repository import run_row
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.session_activity import SessionActivity, SessionActivityItem, SessionStop
from zeekagent.domain.subagent_events import SubagentTaskEventPayload


def activity(session_id: str, records: Rows) -> SessionActivity:
    blockers = deletion_blockers(records)
    items = [SessionActivityItem.model_validate(item) for item in blockers]
    seen = {(item.kind, item.id, item.status) for item in items}
    for row in records.get("zeek_agent_tasks", []):
        identity = ("agent_task", row["id"], row["status"])
        if identity not in seen:
            items.append(SessionActivityItem(kind=identity[0], id=identity[1], status=identity[2]))
    return SessionActivity(session_id=session_id, can_delete=not blockers, resources=items)


class SessionActivityService:
    def __init__(self, database: Database, runs: RunService, jobs: JobService) -> None:
        self.database, self.runs, self.jobs = database, runs, jobs
        self.signal: Callable[[Rows], Awaitable[None]] | None = None

    async def get(self, session_id: str) -> SessionActivity:
        async with self.database.engine.connect() as connection:
            await require_session(connection, session_id)
            return activity(session_id, await deletion_records(connection, [session_id]))

    async def stop(
        self, session_id: str, request: SessionStop, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree."
            )

        async def cancel(transaction: Transaction) -> MutationResult:
            connection = transaction.connection
            session = await require_session(connection, session_id)
            if session["version"] != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The session version changed.", 412)
            records = await deletion_records(connection, [session_id])
            # Cancellation is durable before signals. No process ID is treated as ownership.
            for row in records.get("zeek_jobs", []):
                await self.jobs.request_cancel(transaction, row["id"])
            leased = {row["task_id"] for row in records.get("zeek_agent_task_leases", [])}
            leased.update(
                row["task_id"] for row in records.get("zeek_development_file_ownership", [])
            )
            effects_pending = bool(records.get("zeek_operations") or records.get("zeek_processes"))
            for row in records.get("zeek_agent_tasks", []):
                if row["status"] == "unknown":
                    continue
                value = await connection.scalar(
                    select(agent_tasks.c.snapshot_json).where(agent_tasks.c.id == row["id"])
                )
                task = AgentTask.model_validate(value)
                status = "cancelling" if task.id in leased or effects_pending else "cancelled"
                if task.status == status:
                    continue
                task = task.model_copy(update={"status": status, "revision": task.revision + 1})
                await connection.execute(
                    update(agent_tasks)
                    .where(agent_tasks.c.id == task.id)
                    .values(
                        revision=task.revision,
                        snapshot_json=task.model_dump(mode="json"),
                    )
                )
                await AgentTaskRepository(self.database, task.development_id)._event(
                    connection, task
                )
                run = await run_row(connection, task.run_id)
                await transaction.append_event(
                    EventDraft(
                        type="subagent.event",
                        session_id=run["session_id"],
                        run_id=task.run_id,
                        generation=task.generation,
                        invocation_id=task.invocation_id,
                        payload=SubagentTaskEventPayload(
                            action="cancel_requested",
                            task_id=task.id,
                            development_id=task.development_id,
                            status=task.status,
                            revision=task.revision,
                        ).model_dump(mode="json"),
                    )
                )
            for row in records.get("zeek_runs", []):
                current = await run_row(connection, row["id"])
                await self.runs.request_cancel(
                    transaction, current, "Stop all work in this session."
                )
                if current["worker_owner"] is None and not leased and not effects_pending:
                    await self.runs._transition(
                        transaction, await run_row(connection, row["id"]), "cancelled"
                    )
            # Also settle orphaned execution metadata; never infer completed effects from time.
            for row in records.get("zeek_development_executions", []):
                run = await run_row(connection, row["run_id"])
                if run["status"] in {"cancelled", "failed", "succeeded"}:
                    await finish_development(
                        connection, row["development_id"], row["run_id"], succeeded=False
                    )
            state = activity(session_id, await deletion_records(connection, [session_id]))
            return MutationResult(status_code=202, body=state.model_dump(mode="json"))

        result = await self.database.mutate(
            "POST",
            f"/api/v1/sessions/{session_id}/stop",
            key,
            request.model_dump(mode="json"),
            cancel,
            semantic_headers={"If-Match": f'"{version}"'},
        )
        if self.signal is not None:
            # Replaying the acknowledgement may repeat signals, never business effects.
            async with self.database.engine.connect() as connection:
                records = await deletion_records(connection, [session_id])
            await self.signal(records)
        return result
