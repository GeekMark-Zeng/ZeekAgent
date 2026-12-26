"""Host approval must cover the executable, arguments and the same physical directory."""

import json
import os

import pytest

from tests.compatibility.native_service import API, resource
from tests.compatibility.test_native_external_files import decide, pending, requested
from tests.compatibility.test_native_files import _tool_messages
from tests.compatibility.test_native_runtime import FINAL

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)

DONE = tuple(status for status in FINAL if status != "waiting_approval")


def shell(root, args, **options):
    return requested(root, "run_shell", args, harness="standard", **options)


def marker_args(path):
    return {
        "program": "node",
        "argv": [
            "-e",
            "require('node:fs').writeFileSync(process.argv[1], 'ok', {flag: 'wx'})",
            str(path),
        ],
        "sandbox_permissions": "require_escalated",
        "justification": "Create the named local test marker.",
    }


def test_workspace_permission_can_approve_a_single_explicit_host_command(tmp_path):
    marker = tmp_path / "approved.txt"
    args = marker_args(marker)
    with shell(tmp_path, args) as case:
        item = pending(case)
        assert not marker.exists()
        action = item["normalized_action"]
        assert action["execution_scope"] == "native"
        assert action["arguments"]["argv"] == args["argv"]
        assert item["editable_args"] == args
        assert os.path.isabs(action["argv"][0]) and os.path.isabs(action["resolved_cwd"])
        decide(case, item)
        result = resource(case.client, case.path, DONE)
        assert marker.read_text() == "ok", result.get("reason")
        # A process receipt cannot stand in for the missing independent evidence.
        assert result["status"] == "failed"
        assert "Verification" in result["reason"]
        assert (
            resource(case.client, "/sessions/" + case.session)["permission_level"]
            == "workspace_full"
        )


def test_switching_the_approved_directory_does_not_start_the_command(tmp_path):
    directory = tmp_path / "outside"
    directory.mkdir()
    args = {"command": "Set-Content -Path marker.txt -Value ok", "cwd": str(directory)}
    with shell(tmp_path, args) as case:
        item = pending(case)
        assert item["normalized_action"]["arguments"]["command"] == args["command"]
        saved = directory.rename(tmp_path / "saved")
        directory.mkdir()
        decide(case, item)
        final = resource(case.client, case.path, DONE)
        assert not (directory / "marker.txt").exists()
        assert not (saved / "marker.txt").exists()
        assert final["status"] != "waiting_approval"
        assert "changed" in json.dumps(_tool_messages(case.requests[-1])).lower()


def test_declining_host_access_does_not_start_the_command(tmp_path):
    marker = tmp_path / "denied.txt"
    with shell(tmp_path, marker_args(marker)) as case:
        item = pending(case)
        assert item["allowed_grant_scopes"] == ["none"]
        decide(case, item, "reject")
        resource(case.client, case.path, DONE)
        assert not marker.exists()


def test_replacement_has_its_own_exact_approval_and_cannot_use_the_original_argv(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    with shell(tmp_path, marker_args(first)) as case:
        original = pending(case)
        decide(case, original, "edit", edited_args=marker_args(second))
        current = pending(case)
        assert current["request_version"] == original["request_version"] + 1
        assert current["edited_from_approval_id"] == original["id"]
        assert current["normalized_action"]["argv"][1:] == marker_args(second)["argv"]
        assert not first.exists() and not second.exists()
        decide(case, current)
        resource(case.client, case.path, DONE)
        assert second.read_text() == "ok" and not first.exists()


def test_readonly_run_cannot_request_host_access(tmp_path):
    marker = tmp_path / "denied.txt"
    with shell(tmp_path, marker_args(marker), permission="workspace_readonly") as case:
        run = resource(case.client, case.path, FINAL)
        assert not run.get("pending_approval_ids")
        assert not marker.exists()


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("cmd", 'echo OK> "file with spaces.txt"'),
        ("powershell", "Set-Content -LiteralPath 'file with spaces.txt' -Value 'OK'"),
    ],
)
def test_explicit_outside_directory_requires_approval_even_for_literal_commands(
    tmp_path, name, body
):
    outside = tmp_path / "external folder"
    outside.mkdir()
    marker = outside / "file with spaces.txt"
    with shell(tmp_path, {"cwd": str(outside), "command": body, "shell": name}) as case:
        item = pending(case)
        action = item["normalized_action"]
        assert action["resolved_cwd"] == str(outside.resolve())
        assert action["execution_scope"] == "native"
        assert not marker.exists()
        decide(case, item)
        resource(case.client, case.path, DONE)
        assert marker.read_text().strip() == "OK"


def test_workspace_script_cannot_write_to_a_sibling(tmp_path):
    marker = tmp_path / "outside.txt"
    args = {
        "command": "Write-Output 'CHECK-123'; "
        f"Set-Content -LiteralPath '{marker}' -Value 'forbidden'"
    }
    with shell(tmp_path, args) as case:
        run = resource(case.client, case.path, FINAL)
        assert not run.get("pending_approval_ids")
        assert not marker.exists()
        assert any(
            result.get("stdout", "").strip() == "CHECK-123"
            for req in case.requests
            for result in _tool_messages(req)
        )


def test_pending_host_approval_cannot_outlive_its_workspace_permission(tmp_path):
    marker = tmp_path / "downgraded.txt"
    with shell(tmp_path, marker_args(marker)) as case:
        item = pending(case)
        path = "/sessions/" + case.session
        session = resource(case.client, path)
        case.client.patch(
            API + path,
            json={"permission_level": "workspace_readonly"},
            headers={"If-Match": f'"{session["version"]}"'},
        ).raise_for_status()
        reply = case.client.post(
            API + "/approvals/" + item["id"] + "/decisions",
            headers={"If-Match": f'"{item["version"]}"', "Idempotency-Key": "stale-host-decision"},
            json={
                "decision": "approve",
                "expected_version": item["request_version"],
                "action_digest": item["action_digest"],
                "grant_scope": "none",
            },
        )
        assert reply.status_code in {403, 409, 412}, reply.text
        assert not marker.exists()


def test_another_workspace_cannot_be_used_as_a_host_working_directory(tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    args = {"command": "Set-Content -Path marker -Value ok", "cwd": str(other)}
    with shell(tmp_path, args, protected=other) as case:
        run = resource(case.client, case.path, FINAL)
        assert run["status"] != "waiting_approval"
        assert not (other / "marker").exists()


@pytest.mark.parametrize("directory", ["relative", "absolute", "root"])
def test_workspace_cwd_uses_the_same_sandbox_for_relative_and_absolute_paths(tmp_path, directory):
    project = tmp_path / "project"
    nested = project / "nested"
    nested.mkdir(parents=True)
    (nested / "probe.txt").write_text("nested")
    (project / "probe.txt").write_text("project")
    cwd = {"relative": "nested", "absolute": str(nested), "root": str(project)}[directory]
    args = {
        "program": "node",
        "argv": ["-p", "require('node:fs').readFileSync('probe.txt','utf8')"],
        "cwd": cwd,
    }
    with shell(tmp_path, args) as case:
        run = resource(case.client, case.path, FINAL)
        assert not run.get("pending_approval_ids")
        result = _tool_messages(case.requests[-1])[-1]
        assert result.get("exit_code") == 0, result
        assert result["stdout"].strip() == ("project" if directory == "root" else "nested")
        operations = resource(case.client, case.path + "/operations")["items"]
        (command,) = [
            op["normalized_action"]
            for op in operations
            if op["normalized_action"].get("adapter") == "run_shell"
        ]
        assert command.get("kind") != "host_command" and not command["high_risk"]
        assert command["arguments"]["cwd"] == ("." if directory == "root" else "nested")


def test_explicit_host_command_inside_workspace_still_requires_its_own_approval(tmp_path):
    nested = tmp_path / "project" / "nested"
    nested.mkdir(parents=True)
    marker = tmp_path / "approved.txt"
    args = {**marker_args(marker), "cwd": str(nested)}
    with shell(tmp_path, args) as case:
        item = pending(case)
        assert item["editable_args"] == args
        assert item["allowed_grant_scopes"] == ["none"]
        assert item["normalized_action"]["resolved_cwd"] == str(nested.resolve())
        assert not marker.exists()
        decide(case, item)
        resource(case.client, case.path, DONE)
        assert marker.read_text() == "ok"


def test_absolute_cwd_cannot_select_a_nested_registered_project(tmp_path):
    nested = tmp_path / "project" / "another-project"
    nested.mkdir(parents=True)
    args = {"program": "node", "argv": ["-p", "42"], "cwd": str(nested)}
    with shell(tmp_path, args, protected=nested) as case:
        run = resource(case.client, case.path, FINAL)
        assert not run.get("pending_approval_ids")
        operations = resource(case.client, case.path + "/operations")["items"]
        assert all(op["normalized_action"].get("adapter") != "run_shell" for op in operations)


def test_editing_a_host_request_to_an_absolute_workspace_cwd_requires_a_new_decision(tmp_path):
    project = tmp_path / "project"
    marker = tmp_path / "original.txt"
    replacement = {"program": "node", "argv": ["-p", "42"], "cwd": str(project)}
    with shell(tmp_path, marker_args(marker)) as case:
        first = pending(case)
        decide(case, first, "edit", edited_args=replacement)
        revised = pending(case)
        assert revised["edited_from_approval_id"] == first["id"]
        assert revised["editable_args"] == replacement
        assert revised["normalized_action"]["arguments"]["cwd"] == "."
        assert revised["normalized_action"].get("kind") != "host_command"
        assert not marker.exists()
        decide(case, revised, "reject")
        resource(case.client, case.path, DONE)
        assert not marker.exists()


def test_workspace_shell_finds_the_registered_toolchain_without_inheriting_private_environment(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("ZEEK_TEST_PRIVATE_LOCAL", "never-forward-this")
    args = {"command": "node -p \"process.env.ZEEK_TEST_PRIVATE_LOCAL || 'registered-node'\""}
    with shell(tmp_path, args) as case:
        result = resource(case.client, case.path, FINAL)
        assert result["status"] != "waiting_approval"
        commands = [
            item for body in case.requests for item in _tool_messages(body) if "exit_code" in item
        ]
        assert commands and commands[-1]["exit_code"] == 0
        assert commands[-1]["stdout"].strip() == "registered-node"
