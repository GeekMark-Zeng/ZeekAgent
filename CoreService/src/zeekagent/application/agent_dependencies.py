"""Prevent source deletion from breaking explicit or otherwise unresolved agent references."""

from sqlalchemy import select

from zeekagent.configuration.agent_catalog import AgentCatalog, resolve_reference
from zeekagent.configuration.agent_definitions import resolve_definition
from zeekagent.domain.agents import Agent
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.persistence.conversation_tables import workspaces
from zeekagent.persistence.resource_tables import resource_catalog


async def require_unreferenced(catalog: AgentCatalog, identifier: str) -> None:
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
    agents = [Agent.model_validate(value) for value in values]
    declarations = {agent.id: resolve_definition(agent.definition) for agent in agents}
    dependents = set()
    for scope in [None, *workspace_ids]:
        candidates = [agent for agent in agents if agent.source.scope_id in {None, scope}]
        remaining = [agent for agent in candidates if agent.id != identifier]
        for parent in candidates:
            if parent.id == identifier:
                continue
            for reference in declarations[parent.id].sub_agents:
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
