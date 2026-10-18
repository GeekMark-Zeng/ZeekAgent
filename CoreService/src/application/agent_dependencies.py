"""Prevent source deletion from breaking explicit or otherwise unresolved agent references."""

from sqlalchemy import select

from zeekagent.configuration.agent_catalog import AgentCatalog, resolve_reference
from zeekagent.configuration.agent_definitions import resolve_definition
from zeekagent.domain.agents import Agent
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.persistence.agent_task_tables import agent_tasks
from zeekagent.persistence.conversation_tables import sessions, workspaces
from zeekagent.persistence.resource_tables import resource_catalog
from zeekagent.persistence.run_tables import config_snapshots, runs
from zeekagent.persistence.workflow_versions import require_no_workflow_references


async def require_unreferenced(catalog: AgentCatalog, identifier: str) -> None:
    await require_no_workflow_references(catalog.database, "agent", identifier)
    async with catalog.database.engine.connect() as connection:
        workspace_ids = list((await connection.scalars(select(workspaces.c.id))).all())
    await catalog.refresh(None)
    for workspace_id in workspace_ids:
        await catalog.refresh(workspace_id)
    async with catalog.database.engine.connect() as connection:
        values = list(
            (
                await connection.scalars(
                    select(resource_catalog.c.snapshot_json).where(
                        resource_catalog.c.kind == "agent", resource_catalog.c.deleted.is_(False)
                    )
                )
            ).all()
        )
        session_rows = (
            (
                await connection.execute(
                    select(sessions.c.id, sessions.c.workspace_id, sessions.c.default_agent)
                )
            )
            .mappings()
            .all()
        )
        active = (
            (
                await connection.execute(
                    select(runs.c.id, config_snapshots.c.snapshot_json)
                    .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
                    .where(runs.c.status.not_in(["succeeded", "failed", "cancelled"]))
                )
            )
            .mappings()
            .all()
        )
    agents = [Agent.model_validate(value) for value in values]
    declarations = {agent.id: resolve_definition(agent.definition) for agent in agents}
    dependents = set()
    for run in active:
        binding = run["snapshot_json"].get("agent_binding")
        if isinstance(binding, dict) and binding.get("id") == identifier:
            dependents.add(run["id"])
    async with catalog.database.engine.connect() as connection:
        task_values = await connection.scalars(
            select(agent_tasks.c.snapshot_json).where(
                agent_tasks.c.snapshot_json["status"].as_string().not_in(["accepted", "cancelled"])
            )
        )
        for task in task_values:
            template = (task.get("execution_binding") or {}).get("template")
            if isinstance(template, dict) and template.get("id") == identifier:
                dependents.add(task["id"])
    for scope in [None, *workspace_ids]:
        candidates = [agent for agent in agents if agent.source.scope_id in {None, scope}]
        remaining = [agent for agent in candidates if agent.id != identifier]
        for session in session_rows:
            if session["workspace_id"] != scope:
                continue
            selected = resolve_reference(candidates, session["default_agent"])
            fallback = resolve_reference(remaining, session["default_agent"])
            if (
                selected is not None
                and selected.id == identifier
                and (fallback is None or fallback.definition.type != "main")
            ):
                dependents.add(session["id"])
        for parent in candidates:
            if parent.id == identifier:
                continue
            for reference in declarations[parent.id].delegation.template_refs:
                selected = resolve_reference(candidates, reference)
                if selected is None or selected.id != identifier:
                    continue
                fallback = resolve_reference(remaining, reference)
                if fallback is None or fallback.definition.type != selected.definition.type:
                    dependents.add(parent.id)
    if dependents:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Other agent declarations still reference this source.",
            409,
            details={"referenced_by": [item for item in sorted(dependents)]},
        )
