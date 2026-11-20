"""Read the live session authority while role boundaries remain in the run snapshot."""

from zeekagent.domain.tool_permissions import ToolPermissionSnapshot, narrower_permission
from zeekagent.modules.execution.internal.configuration.model_selection import ModelResolver
from zeekagent.modules.execution.internal.configuration.tool_permissions import tool_permissions
from zeekagent.modules.storage.api.run_access import read_run_access


async def current_permissions(
    resolver: ModelResolver, session_id: str, run_id: str
) -> ToolPermissionSnapshot:
    async with resolver.database.engine.connect() as connection:
        level, limit = await read_run_access(connection, session_id, run_id)
    snapshot = tool_permissions(level)
    if limit is not None:
        snapshot.session.automatic_level = narrower_permission(level, limit.permission_level)
        snapshot.run_ceiling = limit.permission_level
    return snapshot
