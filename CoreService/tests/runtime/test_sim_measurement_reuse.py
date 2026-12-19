"""A dedicated measurement has one real receipt unless fresh execution is requested."""

from contextlib import nullcontext

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute, replies
from zeekagent.modules.agent.internal.verification.verification_context import (
    verification_repair_scope,
)


@pytest.mark.parametrize(
    "variant",
    ["unchanged", "edited", "fresh", "ordinary", "mixed", "failed", "documentation", "development"],
)
async def test_repair_only_reuses_a_successful_unchanged_dedicated_measurement(
    execution, tmp_path, variant
):
    session = await workspace_session(execution, tmp_path / "project")
    module = "test_checks" if variant == "ordinary" else "test_benchmark"
    path = module + ".py"
    content = (
        "import unittest\nclass Sample(unittest.TestCase):\n"
        "    def test_measure(self):\n"
        f"        self.assertTrue({variant != 'failed'})\n"
    )
    command = {
        "program": "python",
        "argv": ["-B", "-m", "unittest", "-v", module],
        "input_paths": [path],
    }
    if variant == "mixed":
        command["argv"].append("test_checks")
        command["input_paths"].append("test_checks.py")
    writes = [[("write", {"path": p, "content": content})] for p in command["input_paths"]]
    second = dict(command, remeasure=True) if variant == "fresh" else command

    def change(payload):
        digest = replies(payload)[0]["digest"]
        return [
            ("write", {"path": path, "content": content + "# Changed\n", "expected_digest": digest})
        ]

    repair = verification_repair_scope([{"instructions": "Repair missing checks."}])
    with nullcontext() if variant == "development" else repair:
        calls = await execute(
            execution,
            session,
            mode="sim",
            actions=[
                *writes,
                [("run", command)],
                *([change] if variant == "edited" else []),
                *(
                    [[("write", {"path": "README.md", "content": "Usage"})]]
                    if variant == "documentation"
                    else []
                ),
                [("run", second)],
            ],
        )
    checks = [row for row in replies(calls[-1]) if "process_id" in row]
    assert len(checks) == 2, replies(calls[-1])[-1]
    first, last = checks
    assert first["exit_code"] == last["exit_code"] == (1 if variant == "failed" else 0)
    repeated = variant in {"unchanged", "documentation"}
    assert (first["process_id"] == last["process_id"]) == repeated
    assert last.get("reused_measurement", False) == repeated
