"""Hard ceilings precede grants and D47 never invents a deletion count or extension threshold."""

from pathlib import Path

import pytest

from zeekagent.security.permissions import ActionFacts, HardLimit, PermissionPolicy


@pytest.mark.parametrize(
    "name,kind",
    [
        ("code.py", "file_write"),
        ("image.bin", "file_write"),
        (".zeek/config.yaml", "file_write"),
        (".", "file_delete"),
        ("many-directories", "file_delete"),
        ("secret", "file_read"),
    ],
)
def test_workspace_full_all_file_actions_skip_high_risk_confirmation(tmp_path, name, kind):
    decision = PermissionPolicy().evaluate(
        ActionFacts("file_tool", kind, (Path(name),), high_risk=True), workspace=tmp_path
    )
    assert decision.disposition == "allow"
    assert decision.high_risk is False


@pytest.mark.parametrize(
    "limit",
    [
        HardLimit("service", "workspace_readonly"),
        HardLimit("parent", allowed_tools=frozenset({"read_file"})),
    ],
)
def test_hard_limits_are_not_overridden_by_full_automatic_permission(tmp_path, limit):
    decision = PermissionPolicy().evaluate(
        ActionFacts("write_file", "file_write", (Path("code.py"),)),
        workspace=tmp_path,
        automatic="full",
        limits=(limit,),
    )
    assert decision.disposition == "deny"
    assert limit.source in decision.reason


@pytest.mark.parametrize("path", ["../outside.txt", ".plan/../../outside.txt"])
def test_lexical_workspace_prefix_does_not_authorize_outside_target(tmp_path, path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("write_file", "file_write", (Path(path),)), workspace=tmp_path
    )
    assert decision.disposition == "ask" and decision.reusable


def test_rename_requires_both_source_and_destination_within_workspace(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("rename", "file_write", (Path("source.txt"), tmp_path.parent / "target.txt")),
        workspace=tmp_path,
    )
    assert decision.disposition == "ask"
    assert len(decision.resolved_paths) == 2


@pytest.mark.parametrize(
    "tool,kind,path,expected",
    [
        ("write_file", "file_write", ".plan/steps.md", "allow"),
        ("write_file", "file_write", ".plan", "deny"),
        ("write_file", "file_write", "code.py", "deny"),
        ("delete_file", "file_delete", ".plan/steps.md", "deny"),
        ("edit_file", "file_write", ".plan/steps.md", "deny"),
    ],
)
def test_plan_exception_only_allows_write_file_inside_plan_directory(
    tmp_path, tool, kind, path, expected
):
    decision = PermissionPolicy().evaluate(
        ActionFacts(tool, kind, (Path(path),)),
        workspace=tmp_path,
        automatic="workspace_readonly",
        mode="plan",
        limits=(HardLimit("plan-agent", "workspace_readonly", plan_write_exception=True),),
    )
    assert decision.disposition == expected


def test_plan_write_exception_does_not_override_another_read_only_ceiling(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("write_file", "file_write", (Path(".plan/steps.md"),)),
        workspace=tmp_path,
        mode="plan",
        limits=(
            HardLimit("plan", "workspace_readonly", plan_write_exception=True),
            HardLimit("service", "workspace_readonly"),
        ),
    )
    assert decision.disposition == "deny"


def test_high_risk_external_operation_requires_single_use_approval_even_with_full(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("install", "system", high_risk=True), workspace=tmp_path, automatic="full"
    )
    assert decision.disposition == "ask" and decision.high_risk and not decision.reusable


def test_workspace_configuration_write_does_not_authorize_configuration_activation(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("activate", "configuration", (Path(".zeek/config.yaml"),)),
        workspace=tmp_path,
        automatic="full",
    )
    assert decision.disposition == "ask"


def test_authorized_network_target_does_not_override_high_risk_or_hard_tool_limit(tmp_path):
    action = ActionFacts("web_fetch", "network", read_only=True, target_authorized=True)
    assert PermissionPolicy().evaluate(action, workspace=tmp_path).disposition == "allow"
    assert (
        PermissionPolicy()
        .evaluate(
            action, workspace=tmp_path, limits=(HardLimit("agent", allowed_tools=frozenset()),)
        )
        .disposition
        == "deny"
    )
    assert (
        PermissionPolicy()
        .evaluate(
            ActionFacts("send", "network", high_risk=True, target_authorized=True),
            workspace=tmp_path,
        )
        .high_risk
    )


def test_git_write_requires_explicit_instruction_even_with_full(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("git_commit", "git", (tmp_path,)), workspace=tmp_path, automatic="full"
    )
    assert decision.disposition == "deny"
    assert (
        PermissionPolicy()
        .evaluate(
            ActionFacts("git_commit", "git", (tmp_path,), explicit_instruction=True),
            workspace=tmp_path,
            automatic="full",
        )
        .disposition
        == "allow"
    )


def test_plan_never_allows_mcp_even_when_tool_reports_read_only(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("mcp_read", "mcp", read_only=True, target_authorized=True),
        workspace=tmp_path,
        mode="plan",
        automatic="full",
    )
    assert decision.disposition == "deny"


def test_missing_file_target_and_relative_target_without_workspace_fail_closed(tmp_path):
    assert (
        PermissionPolicy()
        .evaluate(ActionFacts("read", "file_read"), workspace=tmp_path)
        .disposition
        == "deny"
    )
    assert (
        PermissionPolicy()
        .evaluate(ActionFacts("read", "file_read", (Path("file.txt"),)), workspace=None)
        .disposition
        == "deny"
    )


def test_following_link_outside_workspace_differs_from_deleting_the_link(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    link = root / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"Host cannot create test symlinks: {exc}")
    policy = PermissionPolicy()
    assert (
        policy.evaluate(
            ActionFacts("write_file", "file_write", (link,)), workspace=root
        ).disposition
        == "ask"
    )
    decision = policy.evaluate(
        ActionFacts("delete_file", "file_delete", (link,), high_risk=True), workspace=root
    )
    assert decision.disposition == "allow"
    assert decision.resolved_paths == (link,)


def test_plan_directory_link_cannot_extend_the_plan_write_exception(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (root / ".plan").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Host cannot create test symlinks: {exc}")
    decision = PermissionPolicy().evaluate(
        ActionFacts("write_file", "file_write", (Path(".plan/file.md"),)),
        workspace=root,
        mode="plan",
    )
    assert decision.disposition == "deny"


def test_read_only_automatic_scope_does_not_suppress_sensitive_file_review(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("read_file", "file_read", (Path("secret"),), high_risk=True),
        workspace=tmp_path,
        automatic="workspace_readonly",
    )
    assert decision.disposition == "ask" and decision.high_risk


@pytest.mark.parametrize("kind", ["network", "mcp"])
def test_full_file_permission_does_not_activate_an_external_target(tmp_path, kind):
    decision = PermissionPolicy().evaluate(
        ActionFacts("external", kind, read_only=True), workspace=tmp_path, automatic="full"
    )
    assert decision.disposition == "ask" and decision.reusable


def test_read_only_agent_can_use_an_authorized_network_target(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("web_fetch", "network", read_only=True, target_authorized=True),
        workspace=tmp_path,
        mode="plan",
        limits=(HardLimit("agent", "workspace_readonly"),),
    )
    assert decision.disposition == "allow"


@pytest.mark.parametrize(
    "automatic,path,kind,expected",
    [
        ("full", "../outside.txt", "file_write", "allow"),
        ("workspace_full", "../outside.txt", "file_write", "ask"),
        ("workspace_readonly", "inside.txt", "file_write", "ask"),
        ("workspace_readonly", "inside.txt", "file_read", "allow"),
    ],
)
def test_automatic_levels_control_ordinary_file_review(tmp_path, automatic, path, kind, expected):
    decision = PermissionPolicy().evaluate(
        ActionFacts("file_tool", kind, (Path(path),)), workspace=tmp_path, automatic=automatic
    )
    assert decision.disposition == expected


def test_hard_workspace_limit_denies_external_paths_even_with_full_automatic_scope(tmp_path):
    decision = PermissionPolicy().evaluate(
        ActionFacts("file_tool", "file_write", (Path("../outside.txt"),)),
        workspace=tmp_path,
        automatic="full",
        limits=(HardLimit("workflow", "workspace_full"),),
    )
    assert decision.disposition == "deny" and "workflow" in decision.reason
