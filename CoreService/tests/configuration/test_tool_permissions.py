"""Current session authority separates automatic scope from role restrictions."""

import pytest

from zeekagent.modules.execution.internal.configuration.tool_permissions import tool_permissions
from zeekagent.modules.execution.internal.security.permissions import ActionFacts, PermissionPolicy


@pytest.mark.parametrize(
    "level,inside,expected",
    [
        ("workspace_full", True, "allow"),
        ("workspace_full", False, "ask"),
        ("workspace_readonly", True, "deny"),
        ("full", False, "allow"),
    ],
)
def test_session_file_permission_uses_current_scope(tmp_path, level, inside, expected):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = (workspace if inside else tmp_path) / "output.txt"
    snapshot = tool_permissions(level)
    decision = PermissionPolicy().evaluate(
        ActionFacts("write_file", "file_write", (target,)),
        workspace=workspace,
        automatic=snapshot.session.automatic_level,
        limits=snapshot.limits("live"),
    )
    assert decision.disposition == expected
