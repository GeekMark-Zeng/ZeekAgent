"""Parse independent permission ceilings without overlay-based broadening."""

from pydantic import ValidationError

from zeekagent.configuration.files import ConfigurationDocument
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.tool_permissions import ToolPermissionSettings, ToolPermissionSnapshot
from zeekagent.security.permissions import PermissionLevel


def tool_permissions(
    user: ConfigurationDocument,
    workspace: ConfigurationDocument,
    session_level: PermissionLevel | None = None,
) -> ToolPermissionSnapshot:
    if session_level is not None:
        return ToolPermissionSnapshot(
            session=ToolPermissionSettings(automatic_level=session_level, max_level=session_level)
        )
    try:
        return ToolPermissionSnapshot(
            user=ToolPermissionSettings.model_validate(user.settings.get("permissions", {})),
            workspace=ToolPermissionSettings.model_validate(
                workspace.settings.get("permissions", {})
            ),
        )
    except ValidationError:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Tool permission settings are invalid.", 422
        ) from None
