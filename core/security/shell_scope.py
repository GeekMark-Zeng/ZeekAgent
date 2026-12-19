"""Select a command boundary without promoting agent or parent hard ceilings."""

from typing import Literal

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot

CommandScope = Literal["native", "workspace"]


def command_scope(
    frozen: ToolPermissionSnapshot, live: ToolPermissionSnapshot, *, escalated: bool
) -> tuple[CommandScope, bool]:
    limits = (*frozen.limits("frozen"), *live.limits("live"))
    restricted_host = None
    for limit in limits:
        if limit.permission == "workspace_readonly" or (
            limit.allowed_tools is not None and "run_shell" not in limit.allowed_tools
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                f"Command execution is prohibited by {limit.source}.",
                403,
            )
        if limit.permission != "full" and limit.source != "session":
            restricted_host = limit.source
    if escalated:
        if restricted_host is not None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                f"Host execution exceeds the hard permission ceiling of {restricted_host}.",
                403,
            )
        return "native", True
    settings = (*frozen.automatic_settings(frozen=True), *live.automatic_settings())
    if (
        restricted_host is None
        and settings
        and all(setting.automatic_level == "full" for setting in settings)
    ):
        return "native", False
    return "workspace", False
