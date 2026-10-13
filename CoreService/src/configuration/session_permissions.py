"""Read the live session authority while role boundaries remain in the run snapshot."""

from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.configuration.tool_permissions import tool_permissions
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.persistence.resource_scope import require_session


async def current_permissions(resolver: ModelResolver, session_id: str) -> ToolPermissionSnapshot:
    async with resolver.database.engine.connect() as connection:
        session = await require_session(connection, session_id)
    return tool_permissions(session["permission_level"])
