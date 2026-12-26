"""An isolated session cannot substitute local process isolation for a configured container."""

import os

import pytest

from tests.compatibility.native_service import resource
from tests.compatibility.test_native_external_files import requested
from tests.compatibility.test_native_files import _tool_messages
from tests.compatibility.test_native_runtime import FINAL

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)


def test_no_container_never_falls_back_to_a_workspace_command(tmp_path):
    args = {
        "program": "node",
        "argv": ["-e", "require('node:fs').writeFileSync('unexpected.txt', 'wrong boundary')"],
    }
    with requested(
        tmp_path, "run_shell", args, harness="standard", execution_mode="isolated"
    ) as case:
        terminal = resource(case.client, case.path, FINAL)
        assert not (case.project / "unexpected.txt").exists()
        assert not terminal.get("pending_approval_ids")
        ops = resource(case.client, case.path + "/operations")["items"]
        assert all(op["normalized_action"].get("adapter") != "run_shell" for op in ops)
        assert any(
            "isolat" in item.get("error", "").lower()
            for body in case.requests
            for item in _tool_messages(body)
        )


def test_no_host_validation_in_a_container_only_session(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "sample.js").write_text("console.log('unexpected validation')", encoding="utf-8")
    args = {"program": "node", "argv": ["sample.js"], "input_paths": ["sample.js"]}
    with requested(
        tmp_path, "run_validation", args, harness="standard", execution_mode="isolated"
    ) as case:
        resource(case.client, case.path, FINAL)
        ops = resource(case.client, case.path + "/operations")["items"]
        assert all(op["normalized_action"].get("adapter") != "run_validation" for op in ops)
        assert not any(
            tool["function"]["name"] == "run_validation"
            for req in case.requests
            for tool in req.get("tools", [])
        )
