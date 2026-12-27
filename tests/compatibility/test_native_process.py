"""Run through Studio's wire protocol, including the real Windows execution broker."""

import os

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Requires Windows process isolation and the native service.",
)


@pytest.mark.parametrize("mode", ["standard", "sim"])
def test_benchmark_is_executed_once_and_reused_without_granting_acceptance(tmp_path, mode):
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
                tool="run" if mode == "sim" else "run_validation",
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
        # The formal checklist is bounded at 256 passages. A developer's own
        # command history must not depend on building that checklist.
        task = "Check the named benchmark."
        if mode == "sim":
            task += "".join(f"\nInput series {i} includes a valid sample." for i in range(270))
        first = begin(
            client,
            task,
            project,
            harness_mode=mode,
            verification_strategy="goal" if mode == "standard" else "standard",
        )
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
        if mode == "standard":
            assert run["status"] == "failed"
            assert report(run)["status"] == "blocked"
        else:
            assert run["status"] == "succeeded"
            assert len(resource(client, run_path(first) + "/processes")["items"]) == 1


def script_reviews(
    tmp_path, task, *, strategy="standard", remeasure=False, folder=False, followup=False
):
    project = tmp_path / "project"
    project.mkdir()
    directory = project / "bench" if folder else project
    directory.mkdir(exist_ok=True)
    (directory / "sample.py").write_text("def cost(i): return i * i\n", encoding="utf-8")
    (directory / "benchmark.py").write_text(
        """import json, time
from sample import cost
start = time.perf_counter()
work = sum(cost(i) for i in range(10000))
duration = time.perf_counter() - start
print(json.dumps({"items": work, "duration": duration, "device": "fixture"}))
""",
        encoding="utf-8",
    )
    measured, references = [], []

    def inspect(request):
        if scope := _scope_request(request):
            return scope
        observer = reviewer(request)
        outputs = _tool_messages(request)
        if not outputs:
            extra = {"cwd": "bench"} if folder else {}
            if observer and (remeasure or followup and not references):
                extra["remeasure_process_id"] = measured[0]["process_id"]
            return response(
                tool="run_validation",
                name="observe" if observer else "measure",
                program="python",
                argv=["benchmark.py"] if followup and references else ["-B", "benchmark.py"],
                input_paths=["bench"] if folder else ["benchmark.py", "sample.py"],
                timeout_seconds=60 if observer else 120,
                **extra,
            )
        if observer:
            references.append(outputs[-1])
            return response(tool="report_missing_evidence", reason="No test assertion.")
        measured.append(outputs[-1])
        return response("The benchmark finished.")

    with local_model(route(inspect)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint, tools=True)
        first = begin(
            client, task, project, harness_mode="standard", verification_strategy=strategy
        )
        run = resource(client, run_path(first), FINAL, seconds=24)
        assert measured and references, (run["status"], run.get("reason"))
        source = measured[0]
        processes = resource(client, run_path(first) + "/processes")["items"]
        assert source["new_process_started"] is True and source["exit_code"] == 0
        assert report(run)["status"] == "blocked"
        return source, references, processes


@pytest.mark.parametrize(
    "request_text",
    [
        "Run the benchmark and verify the result.",
        "\u4ea4\u4ed8\u53ef\u91cd\u590d\u7684\u81ea\u52a8\u5316\u6d4b\u8bd5\u5e76\u5b9e\u6d4b\u541e\u5410\u91cf\u3002",
    ],
    ids=["plain", "repeatable-delivery"],
)
def test_script_measurement_is_only_a_reference_during_collection(tmp_path, request_text):
    source, references, processes = script_reviews(tmp_path, request_text)
    assert [row["id"] for row in processes] == [source["process_id"]]
    for observed in references:
        assert observed.get("reused_measurement") is True, observed
        assert observed["new_process_started"] is False
        assert observed["process_id"] == source["process_id"]
        assert observed["source_operation_id"] == source["operation_id"]
        assert observed["stdout"] == source["stdout"]
        assert "stdout_artifact_id" not in observed
        assert "stderr_artifact_id" not in observed


@pytest.mark.parametrize(
    ("task", "options"),
    [
        ("Run the benchmark and verify the result.", {"remeasure": True}),
        ("Run the benchmark and verify the result.", {"strategy": "goal"}),
        ("Each reviewer must run this benchmark independently.", {}),
    ],
)
def test_mandatory_script_executions_each_keep_their_own_process(tmp_path, task, options):
    source, references, processes = script_reviews(tmp_path, task, **options)
    assert len(processes) == 1 + len(references)
    for observed in references:
        assert observed["new_process_started"] is True
        assert observed["process_id"] != source["process_id"]


def test_directory_measurement_reuses_the_original_process_without_a_second_receipt(tmp_path):
    source, references, processes = script_reviews(
        tmp_path, "Run the benchmark and verify the result.", folder=True
    )
    assert len(processes) == 1
    assert all(r["process_id"] == source["process_id"] for r in references)
    assert all(r["reused_measurement"] and not r["new_process_started"] for r in references)


def test_collectors_reference_the_latest_authorized_sample_even_after_bytecode_flag_change(
    tmp_path,
):
    _, references, processes = script_reviews(
        tmp_path, "Run the benchmark and verify the result.", folder=True, followup=True
    )
    first, second = references
    assert first["new_process_started"] is True
    assert len(processes) == 2
    assert second["process_id"] == first["process_id"]
    assert second["source_operation_id"] == first["operation_id"]
    assert second["reused_measurement"] and not second["new_process_started"]
    assert second["source_argv"] == ["-B", "benchmark.py"]
    assert second["stdout"] == first["stdout"]


def test_required_independent_review_needs_its_own_measurement(tmp_path):
    source, references, processes = script_reviews(
        tmp_path, "Run the database transaction benchmark and verify the result."
    )
    assert references[0].get("reused_measurement") is True
    assert references[-1]["new_process_started"] is True
    assert references[-1]["process_id"] != source["process_id"]
    assert len(processes) == 2
