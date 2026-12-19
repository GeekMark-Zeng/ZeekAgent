"""Read owned source observations without exposing raw histories to the scheduler."""

import json

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.api.replay_inputs import read_preview
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import (
    agent_tasks,
    executing_run_id,
)
from zeekagent.adapters.storage.internal.persistence.conversation_tables import messages
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message
from zeekagent.domain.task_constraints import ScopeTarget


async def observed_verification_files(
    database: Database,
    session_id: str,
    run_id: str,
    generation: int,
    *,
    scope_id: str | None = None,
) -> set[str]:
    """Collect exact successful reads by the owner and its accepted current task executions."""
    async with database.engine.connect() as connection:
        owners = select(invocations.c.id).where(
            invocations.c.run_id == run_id,
            invocations.c.generation == generation,
            invocations.c.id == scope_id
            if scope_id is not None
            else (
                (invocations.c.snapshot_json["kind"].as_string() == "main_agent")
                & invocations.c.parent_id.is_(None)
            ),
        )
        children = {
            task.invocation_id: task
            for value in await connection.scalars(
                select(agent_tasks.c.snapshot_json)
                .join(
                    invocations,
                    invocations.c.id == agent_tasks.c.snapshot_json["invocation_id"].as_string(),
                )
                .where(
                    executing_run_id == run_id,
                    agent_tasks.c.snapshot_json["generation"].as_integer() == generation,
                    agent_tasks.c.snapshot_json["status"].as_string() == "accepted",
                    invocations.c.run_id == run_id,
                    invocations.c.generation == generation,
                    invocations.c.parent_id.in_(owners),
                    invocations.c.status == "succeeded",
                    invocations.c.snapshot_json["task_id"].as_string() == agent_tasks.c.id,
                )
            )
            if (task := AgentTask.model_validate(value)).managed_by == "coordinator"
            and task.execution_epoch > 0
            and not task.retired
        }
        records = list(
            await connection.scalars(
                message_view(session_id, role="tool").where(
                    messages.c.invocation_id.in_(owners)
                    | messages.c.invocation_id.in_(list(children))
                )
            )
        )
    paths = set()
    for value in records:
        message = Message.model_validate(value)
        child = children.get(message.invocation_id)
        for block in message.content_blocks:
            if (
                block.type != "tool_result"
                or block.tool_name != "read_file"
                or not isinstance(block.data, dict)
                or block.data.get("status") != "success"
            ):
                continue
            try:
                result = json.loads(block.text or "")
            except ValueError:
                continue
            if not isinstance(result, dict) or not isinstance(result.get("path"), str):
                continue
            path = result["path"]
            if (
                child is None
                or child.contract.read_paths is None
                or any(target.matches(path) for target in child.contract.read_paths)
            ):
                paths.add(path)
    return paths


async def replay_verification_targets(
    database: Database,
    preview_id: str,
    session_id: str,
    invocation_ids: list[str],
) -> list[ScopeTarget]:
    """Recover admitted read scopes for checks recorded in the selected checkpoint only."""
    if not invocation_ids:
        return []
    preview, _ = await read_preview(database, preview_id)
    if preview.session_id != session_id:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Replay inputs belong to another session.", 403
        )
    async with database.engine.connect() as connection:
        values = await connection.scalars(
            select(agent_tasks.c.snapshot_json).where(
                executing_run_id == preview.source_run_id,
                agent_tasks.c.snapshot_json["generation"].as_integer()
                <= preview.checkpoint_generation,
                agent_tasks.c.snapshot_json["invocation_id"].as_string().in_(invocation_ids),
                agent_tasks.c.snapshot_json["managed_by"].as_string() == "verification",
            )
        )
        selected = {
            (target.kind, target.path): target
            for value in values
            for target in (AgentTask.model_validate(value).contract.read_paths or [])
        }
    return [selected[key] for key in sorted(selected)]


async def completed_child_tasks(
    connection: AsyncConnection, run_ids: set[str], development_id: str
) -> list[AgentTask]:
    """Match the executing run and generation, not the task's original admission key."""
    values = await connection.scalars(
        select(agent_tasks.c.snapshot_json)
        .join(
            invocations,
            invocations.c.id == agent_tasks.c.snapshot_json["invocation_id"].as_string(),
        )
        .where(
            agent_tasks.c.development_id == development_id,
            executing_run_id.in_(run_ids),
            agent_tasks.c.snapshot_json["status"].as_string().in_(["accepted", "succeeded"]),
            invocations.c.run_id == executing_run_id,
            or_(
                invocations.c.snapshot_json["task_id"].as_string().is_(None),
                invocations.c.snapshot_json["task_id"].as_string() == agent_tasks.c.id,
            ),
            invocations.c.generation == agent_tasks.c.snapshot_json["generation"].as_integer(),
            invocations.c.status == "succeeded",
            invocations.c.snapshot_json["kind"].as_string().in_(["subagent", "command_check"]),
        )
    )
    return [AgentTask.model_validate(value) for value in values]
