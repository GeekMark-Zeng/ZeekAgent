"""Freeze an enabled main agent and its inherited definition and provenance."""

from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_catalog import (
    AgentCatalog,
    resolve_reference,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_definitions import (
    resolve_definition,
)
from zeekagent.domain.agents import Agent, AgentBinding, AgentBindingSource
from zeekagent.domain.errors import ErrorCode, ServiceError


async def select_main(
    catalog: AgentCatalog, reference: str, workspace_id: str | None
) -> AgentBinding:
    candidates = await catalog.available(workspace_id)
    agent = resolve_reference(candidates, reference)
    if agent is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "The selected main agent is not available.", 404
        )
    if not agent.enabled:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The selected main agent is disabled or invalid.", 403
        )
    definition = resolve_definition(agent.definition)
    if definition.type != "main":
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The selected agent must be a main agent.", 422
        )
    return bind_definition(agent, candidates)


def bind_definition(agent: Agent, candidates: list[Agent]) -> AgentBinding:
    definition = resolve_definition(agent.definition)
    sources = [agent]
    if agent.definition.extends == "builtin":
        inherited = resolve_reference(candidates, "builtin:" + definition.name)
        if inherited is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The inherited agent source is missing.", 409
            )
        sources.append(inherited)
    return AgentBinding(
        id=agent.id,
        version=agent.version,
        definition=definition,
        source=agent.source,
        sources=[
            AgentBindingSource(id=item.id, version=item.version, digest=str(item.source.digest))
            for item in sources
        ],
    )
