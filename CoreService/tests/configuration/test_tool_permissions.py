"""Tool configuration rejects invalid ceilings and preserves independent scopes."""

import pytest

from zeekagent.configuration.files import ConfigurationDocument
from zeekagent.configuration.tool_permissions import tool_permissions
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        {"max_level": "admin"},
        {"allowed_tools": "read_file"},
        {"automatic_level": True},
        {"unknown": True},
    ],
)
def test_invalid_permission_configuration_is_rejected(value):
    with pytest.raises(ServiceError) as error:
        tool_permissions(
            ConfigurationDocument(settings={"permissions": value}), ConfigurationDocument()
        )
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_project_permission_list_does_not_replace_the_user_ceiling():
    snapshot = tool_permissions(
        ConfigurationDocument(settings={"permissions": {"allowed_tools": ["read_file"]}}),
        ConfigurationDocument(settings={"permissions": {"allowed_tools": ["search_files"]}}),
    )
    limits = snapshot.limits("frozen")
    assert limits[0].allowed_tools == {"read_file"}
    assert limits[1].allowed_tools == {"search_files"}
