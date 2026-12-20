"""A dedicated measurement has one real receipt unless fresh execution is requested."""

from contextlib import nullcontext

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute, replies
from zeekagent.verification.verification_context import (
    verification_repair_scope,
)


@pytest.mark.parametrize(
    "variant",
    [
        "unchanged",
        "edited",
        "fresh",
        "ordinary",
        "mixed",
        "failed",
        "documentation",
        "development",
        "legacy_flag",
        "targeted",
        "foreign",
        "changed_policy",
        "stale_id",
        "deadline",
        "argv",
        "over_deadline",
        "unknown_duration",
    ],
)
async def test_reuse_requires_a_successful_unchanged_dedicated_measurement(
    execution, tmp_path, variant, monkeypatch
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
    if variant in {"deadline", "over_deadline", "unknown_duration"}:
        command["timeout_seconds"] = 600
    if variant == "mixed":
        command["argv"].append("test_checks")
        command["input_paths"].append("test_checks.py")
    writes = [[("write", {"path": p, "content": content})] for p in command["input_paths"]]
    if variant in {"foreign", "changed_policy"}:
        # Model an isolated working view with a separate identity from the verification policy.
        from zeekagent.adapters.engines.langgraph.verification import validation_tools
        from zeekagent.domain.serialization import content_digest

        snapshot = validation_tools.candidate_snapshot
        snapshots = []

        async def projected(*args, **kwargs):
            value = await snapshot(*args, **kwargs)
            identity = content_digest(
                {
                    "view": "stable_main_and_accepted_dependencies",
                    "revision": len(snapshots) if variant == "changed_policy" else 0,
                }
            )
            snapshots.append(identity)
            return {**value, "integrated": False, "capture_config_digest": identity}

        monkeypatch.setattr(validation_tools, "candidate_snapshot", projected)

    if variant in {"over_deadline", "unknown_duration"}:
        from zeekagent.adapters.engines.langgraph.verification import sim_measurements

        original = sim_measurements.reusable_processes

        async def timed(*args, **kwargs):
            rows = await original(*args, **kwargs)
            for row in rows.values():
                row["started_at"] = "2026-01-01T02:00:00Z"
                row["finished_at"] = (
                    None if variant == "unknown_duration" else "2026-01-01T02:03:01Z"
                )
            return rows

        monkeypatch.setattr(sim_measurements, "reusable_processes", timed)

    def second(payload):
        prior = next((r["process_id"] for r in replies(payload) if r.get("process_id")), None)
        if variant in {"deadline", "over_deadline", "unknown_duration"}:
            return [("run", dict(command, timeout_seconds=180))]
        if variant == "argv":
            return [("run", dict(command, argv=["-B", "-m", "unittest", "--verbose", module]))]
        if variant == "legacy_flag":
            return [("run", dict(command, remeasure=True))]
        if variant in {"fresh", "targeted", "stale_id"}:
            return [
                (
                    "run",
                    dict(
                        command, remeasure=prior if variant != "stale_id" else "process_" + "a" * 32
                    ),
                )
            ]
        return [("run", command)]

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
                second,
                *([second] if variant == "targeted" else []),
            ],
        )
    checks = [row for row in replies(calls[-1]) if "process_id" in row]
    if variant == "targeted":
        assert len(checks) == 3
        assert checks[0]["process_id"] != checks[1]["process_id"]
        assert checks[1]["process_id"] == checks[2]["process_id"]
        assert checks[2]["reused_measurement"] and not checks[2]["new_process_started"]
        return
    assert len(checks) == 2, replies(calls[-1])[-1]
    first, last = checks
    assert first["exit_code"] == last["exit_code"] == (1 if variant == "failed" else 0)
    repeated = variant in {
        "unchanged",
        "deadline",
        "documentation",
        "legacy_flag",
        "foreign",
        "stale_id",
        "development",
    }
    assert (first["process_id"] == last["process_id"]) == repeated
    assert last.get("reused_measurement", False) == repeated
