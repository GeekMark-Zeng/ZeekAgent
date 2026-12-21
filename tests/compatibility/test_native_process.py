"""Run through Studio's wire protocol, including the real Windows execution broker."""

import os

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import report, reviewer
from tests.compatibility.test_native_files import _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Requires Windows process isolation and the native service.",
)


def test_benchmark_is_executed_once_and_reused_without_granting_acceptance(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    code = """import unittest

class Measurement(unittest.TestCase):
    def test_benchmark(self):
        self.assertEqual(sum(range(10000)),49995000)
"""
    (project / "test_totals.py").write_text(code, encoding="utf-8")
    original = (project / "test_totals.py").read_bytes()
    observed = []

    def inspect(request):
        if reviewer(request):
            return response(
                tool="report_missing_evidence", reason="No coverage of abnormal inputs."
            )
        results = _tool_messages(request)
        if len(results) < 2:
            return response(
                tool="run",
                name=f"measure-{len(results)}",
                program="python",
                argv=["-B", "-m", "unittest", "-v", "test_totals.Measurement.test_benchmark"],
                input_paths=["test_totals.py"],
                timeout_seconds=15 + len(results),
            )
        observed.extend(results)
        return response("Here are the observed measurements.")

    with local_model(route(inspect)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint, tools=True)
        first = begin(client, "Check the named benchmark.", project, verification_strategy="goal")
        run = resource(client, run_path(first), FINAL, seconds=24)
        assert len(observed) == 2, (run.get("reason"), run["status"])
        original_result, reused = observed
        assert original_result.get("exit_code") == 0, original_result
        assert original_result["new_process_started"] is True
        assert "test_benchmark" in original_result["stderr"]
        assert reused.get("reused_measurement") is True, reused
        assert reused["new_process_started"] is False
        assert reused["process_id"] == original_result["process_id"]
        assert (project / "test_totals.py").read_bytes() == original
        assert list(project.iterdir()) == [project / "test_totals.py"]
        assert run["status"] == "failed"
        assert report(run)["status"] == "blocked"
