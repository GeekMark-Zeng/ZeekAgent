"""Read the session's current authority without changing historical run snapshots."""

from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.configuration.tool_permissions import tool_permissions
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.tool_permissions import ToolPermissionSettings, ToolPermissionSnapshot
from zeekagent.persistence.resource_scope import require_session


async def current_permissions(
    resolver: ModelResolver,
    configuration: RunConfiguration,
    session_id: str,
    frozen: ToolPermissionSnapshot,
) -> ToolPermissionSnapshot:
    async with resolver.database.engine.connect() as connection:
        session = await require_session(connection, session_id)
        level = session["permission_level"]
    if level is None:
        # Internal/imported legacy configurations retain their original policy until selected.
        user, workspace = await resolver.documents(configuration.workspace_id)
        return tool_permissions(user, workspace)
    settings = ToolPermissionSettings(automatic_level=level, max_level=level)
    # This in-memory copy retains role/tool boundaries, but no longer freezes user authority.
    frozen.session = settings
    bindings = [
        configuration.agent_binding,
        configuration.parent_agent_binding,
        *configuration.ancestor_agent_bindings,
    ]
    limits = [frozen.agent, frozen.parent, *frozen.ancestors]
    for binding, limit in zip(bindings, limits, strict=False):
        if (
            binding is not None
            and limit is not None
            and binding.source.scope == "builtin"
            and binding.definition.name in {"build", "tester", "devops"}
        ):
            limit.permission = "full"
    return ToolPermissionSnapshot(session=settings)
