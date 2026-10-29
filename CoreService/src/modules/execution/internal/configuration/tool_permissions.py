"""Freeze the current session authority for tool dispatch."""

from zeekagent.domain.tool_permissions import ToolPermissionSettings, ToolPermissionSnapshot
from zeekagent.modules.contracts.api.permissions import PermissionLevel


def tool_permissions(session_level: PermissionLevel) -> ToolPermissionSnapshot:
    return ToolPermissionSnapshot(
        session=ToolPermissionSettings(
            automatic_level=session_level,
            max_level="full" if session_level == "workspace_full" else session_level,
        )
    )
