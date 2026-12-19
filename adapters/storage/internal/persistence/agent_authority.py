"""Read current agent sources and, for delegated work, its actual workspace in one snapshot."""

from dataclasses import dataclass

from sqlalchemy import literal, select

from zeekagent.adapters.storage.internal.persistence.agent_task_tables import (
    agent_tasks,
    executing_run_id,
)
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.resource_tables import resource_catalog
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.agents import Agent


@dataclass(frozen=True, slots=True)
class AgentAuthority:
    agents: dict[str, Agent]
    task: AgentTask | None


async def read_agent_authority(
    database: Database,
    workspace_id: str | None,
    *,
    agent_ids: set[str] | None,
    task_id: str | None = None,
    development_id: str | None = None,
) -> AgentAuthority:
    """Resolve all layers at one SQL boundary, without locking or caching live permissions."""
    resources = resource_catalog.c
    sources = select(literal("agent"), resources.id, resources.snapshot_json).where(
        resources.kind == "agent",
        resources.deleted.is_(False),
        resources.workspace_id.is_(None) | (resources.workspace_id == workspace_id),
    )
    if agent_ids is not None:
        sources = sources.where(resources.id.in_(agent_ids))
    task = None
    agents: dict[str, Agent] = {}
    async with database.engine.connect() as connection:
        if task_id is None:
            rows = await connection.execute(sources)
        else:
            # The original admission run may differ after a resumed turn. Match the
            # current run and a visible owner before returning the bound task.
            owned_task = (
                select(literal("task"), agent_tasks.c.id, agent_tasks.c.snapshot_json)
                .select_from(
                    agent_tasks.join(runs, runs.c.id == executing_run_id)
                    .join(sessions, sessions.c.id == runs.c.session_id)
                    .outerjoin(workspaces, workspaces.c.id == sessions.c.workspace_id)
                )
                .where(
                    agent_tasks.c.id == task_id,
                    agent_tasks.c.development_id == development_id,
                    sessions.c.workspace_id == workspace_id,
                    sessions.c.deleted_at.is_(None),
                    workspaces.c.deleted_at.is_(None),
                    sessions.c.workspace_id.is_(None) | workspaces.c.id.is_not(None),
                )
            )
            rows = await connection.execute(sources.union_all(owned_task))
    for kind, identifier, raw in rows:
        if kind == "task":
            task = AgentTask.model_validate(raw)
        else:
            agent = Agent.model_validate(raw)
            if agent.id == identifier:
                agents[identifier] = agent
    return AgentAuthority(agents, task)
