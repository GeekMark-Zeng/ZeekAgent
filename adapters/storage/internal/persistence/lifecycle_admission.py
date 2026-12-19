"""Check execution facts before deletion without loading conversation or model history."""

from sqlalchemy import delete, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.elements import ColumnElement

from zeekagent.adapters.storage.internal.persistence.agent_task_lease_tables import (
    agent_task_leases,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    abandon_development,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
    development_file_reservations,
    developments,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership_tables import file_ownership
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.lifecycle_records import Rows, require_idle
from zeekagent.adapters.storage.internal.persistence.mcp_tables import mcp_connections
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies


async def deletion_records(
    connection: AsyncConnection, session_ids: list[str], *, workspace_id: str | None = None
) -> Rows:
    """Read bounded execution metadata without loading history or changing ownership."""
    development_ids = select(developments.c.id).where(developments.c.session_id.in_(session_ids))
    run_ids = (
        select(runs.c.id)
        .where(
            or_(
                runs.c.session_id.in_(session_ids),
                runs.c.id.in_(
                    select(development_executions.c.run_id).where(
                        development_executions.c.development_id.in_(development_ids)
                    )
                ),
                runs.c.id.in_(
                    select(agent_tasks.c.run_id).where(
                        agent_tasks.c.development_id.in_(development_ids)
                    )
                ),
            )
        )
        .cte("deletion_runs")
    )
    scoped_runs = select(run_ids.c.id)
    owners = development_ids.union(select(literal("run:") + run_ids.c.id))
    tasks = (
        select(
            agent_tasks.c.id,
            agent_tasks.c.run_id,
            agent_tasks.c.snapshot_json["invocation_id"].as_string().label("invocation_id"),
            agent_tasks.c.snapshot_json["status"].as_string().label("status"),
        )
        .where(or_(agent_tasks.c.development_id.in_(owners), agent_tasks.c.run_id.in_(scoped_runs)))
        .cte("deletion_tasks")
    )
    copies = select(working_copies.c.id).where(working_copies.c.session_id.in_(session_ids))
    tree = func.json_tree(jobs.c.payload_json).table_valued("key", "value")
    payload_scope: ColumnElement[bool] = (
        tree.c.key.in_(["session_id", "source_session_id"])
    ) & tree.c.value.in_(session_ids)
    if workspace_id is not None:
        payload_scope = or_(payload_scope, tree.c.value == workspace_id)
    job_ids = (
        select(jobs.c.id)
        .where(
            or_(
                jobs.c.run_id.in_(scoped_runs),
                select(tree.c.value).where(payload_scope).exists(),
                jobs.c.payload_json["working_copy_id"].as_string().in_(copies),
                jobs.c.id.in_(
                    select(working_copies.c.job_id).where(
                        working_copies.c.session_id.in_(session_ids)
                    )
                ),
                jobs.c.id.in_(
                    select(mcp_connections.c.job_id).where(
                        mcp_connections.c.session_id.in_(session_ids)
                    )
                ),
            )
        )
        .cte("deletion_jobs")
    )
    task_invocations = select(tasks.c.invocation_id).where(tasks.c.invocation_id.is_not(None))
    effects = (
        select(operations.c.id, operations.c.status)
        .where(
            or_(
                operations.c.run_id.in_(scoped_runs),
                operations.c.job_id.in_(select(job_ids.c.id)),
                operations.c.snapshot_json["invocation_id"].as_string().in_(task_invocations),
            )
        )
        .cte("deletion_effects")
    )
    terminal = ["succeeded", "failed", "cancelled"]
    active_jobs = select(jobs.c.id, jobs.c.status).where(
        jobs.c.id.in_(select(job_ids.c.id)), jobs.c.status.not_in(terminal)
    )
    if workspace_id is not None:
        # Logical workspace deletion need not wait for physical reclamation already admitted
        # for a tombstoned session. Its uncertain effects are still checked through job_ids.
        retired_sessions = select(sessions.c.id).where(
            sessions.c.workspace_id == workspace_id, sessions.c.deleted_at.is_not(None)
        )
        active_jobs = active_jobs.where(
            ~(
                (jobs.c.kind == "session_delete")
                & jobs.c.payload_json["session_id"].as_string().in_(retired_sessions)
            )
        )
    checks = {
        runs.name: select(runs.c.id, runs.c.status).where(
            runs.c.id.in_(scoped_runs), runs.c.status.not_in(terminal)
        ),
        jobs.name: active_jobs,
        operations.name: select(effects).where(effects.c.status.in_(["running", "unknown"])),
        processes.name: select(processes.c.id, processes.c.status).where(
            or_(
                processes.c.run_id.in_(scoped_runs),
                processes.c.operation_id.in_(select(effects.c.id)),
                processes.c.snapshot_json["invocation_id"].as_string().in_(task_invocations),
            ),
            processes.c.status.not_in(["exited", "failed"]),
        ),
        mcp_connections.name: select(
            mcp_connections.c.id,
            mcp_connections.c.status,
            mcp_connections.c.server_id,
            mcp_connections.c.session_id,
            mcp_connections.c.version,
        ).where(
            mcp_connections.c.session_id.in_(session_ids),
            mcp_connections.c.status.not_in(["disconnected", "failed"]),
        ),
        development_executions.name: select(
            development_executions.c.development_id,
            development_executions.c.status,
            development_executions.c.run_id,
            runs.c.status.label("run_status"),
        )
        .join(runs, runs.c.id == development_executions.c.run_id)
        .where(
            development_executions.c.development_id.in_(development_ids),
            development_executions.c.status.in_(["queued", "active"]),
        )
        .distinct(),
        agent_tasks.name: select(tasks.c.id, tasks.c.status, tasks.c.run_id).where(
            tasks.c.status.not_in(["succeeded", "accepted", "failed", "cancelled"])
        ),
        agent_task_leases.name: select(
            agent_task_leases.c.task_id, agent_task_leases.c.owner
        ).where(
            agent_task_leases.c.task_id.in_(select(tasks.c.id)),
            agent_task_leases.c.owner.is_not(None),
        ),
        file_ownership.name: select(file_ownership.c.task_id, file_ownership.c.active)
        .where(file_ownership.c.development_id.in_(owners), file_ownership.c.active.is_(True))
        .distinct(),
    }
    records: Rows = {}
    for name, statement in checks.items():
        records[name] = [dict(row) for row in (await connection.execute(statement)).mappings()]
    return records


async def admit_deletion(
    transaction: Transaction, session_ids: list[str], *, workspace_id: str | None = None
) -> None:
    """Release only settled ownership; a failed safety check rolls everything back."""
    connection = transaction.connection
    records = await deletion_records(connection, session_ids, workspace_id=workspace_id)
    require_idle(records)
    development_ids = select(developments.c.id).where(developments.c.session_id.in_(session_ids))
    owners = development_ids.union(
        select(literal("run:") + runs.c.id).where(runs.c.session_id.in_(session_ids))
    )
    for identifier in await connection.scalars(
        development_ids.where(developments.c.status.not_in(["completed", "cancelled"]))
    ):
        await abandon_development(connection, identifier)
    # History remains until reclamation; these reservations no longer guard a writer.
    await connection.execute(
        delete(development_file_reservations).where(
            development_file_reservations.c.development_id.in_(owners)
        )
    )
