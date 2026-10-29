"""Automatic host permission cannot exceed an agent or parent ceiling."""

import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.tool_permissions import (
    AgentToolLimit,
    ToolPermissionSettings,
    ToolPermissionSnapshot,
)


def permissions(session="workspace_full", agent="full", parent=None):
    return ToolPermissionSnapshot(
        session=ToolPermissionSettings(automatic_level=session, max_level=session),
        agent=AgentToolLimit(permission=agent, allowed_tools=["run_shell"]),
        parent=AgentToolLimit(permission=parent, allowed_tools=["run_shell"]) if parent else None,
    )


@pytest.mark.parametrize("scope", ["agent", "parent"])
def test_full_session_keeps_restricted_agent_or_parent_inside_workspace(scope):
    from zeekagent.modules.execution.internal.runtime.shell_scope import command_scope

    live = permissions("full", **{scope: "workspace_full"})
    assert command_scope(live, live, escalated=False) == ("workspace", False)
    with pytest.raises(ServiceError, match="agent|parent"):
        command_scope(live, live, escalated=True)


def test_workspace_session_requests_specific_host_approval_without_global_grant():
    from zeekagent.modules.execution.internal.runtime.shell_scope import command_scope

    live = permissions()
    assert command_scope(live, live, escalated=False) == ("workspace", False)
    assert command_scope(live, live, escalated=True) == ("native", True)
    assert live.session.max_level == "workspace_full"


def test_readonly_scope_cannot_escalate_a_command():
    from zeekagent.modules.execution.internal.runtime.shell_scope import command_scope

    live = permissions("workspace_readonly")
    with pytest.raises(ServiceError):
        command_scope(live, live, escalated=True)
