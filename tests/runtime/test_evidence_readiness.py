"""Identify missing evidence before review without inferring business success."""

import pytest

from zeekagent.adapters.engines.langgraph.verification.evidence_readiness import readiness_gaps

TEST = "room/test_booking.py"
ENTRY = "room/book.py"
LOG = "test_replay (test_booking.Checks.test_replay) ... ok"
INPUTS = ["room/README.md", TEST, ENTRY]
SCRIPT = """import subprocess, sys, unittest
from pathlib import Path
APP = Path(__file__).resolve().parent / "book.py"
class Checks(unittest.TestCase):
    def test_replay(self):
        subprocess.run([sys.executable, str(APP), 'save'], check=True)
        self.assertEqual(subprocess.run([sys.executable, str(APP), 'replay']).returncode, 0)
"""
ACTION = {
    "tool": "run_validation",
    "execution_scope": "readonly_snapshot",
    "closed_input_paths": INPUTS,
    "argv": ["python", "-m", "unittest", "-v"],
}


def inspect(request, *, actions=None, script=SCRIPT, log=LOG, docs="", stdout="", passes=True):
    return readiness_gaps(
        request,
        INPUTS,
        {TEST: script, "room/README.md": docs},
        {
            "p": {
                "id": "p",
                "status": "exited",
                "exit_code": 0 if passes else 1,
                "termination_reason": "completed",
                "stdout": stdout,
                "assertion_references": [
                    {"reference": {"process_id": "p", "browser_step": 2}, "status": "success"}
                ],
            }
        },
        {"p": ACTION if actions is None else actions},
        {"p": log},
    )


@pytest.mark.parametrize(
    "request_text,docs,conflict",
    [
        (
            "\u91cd\u590d\u8bf7\u6c42\u5e42\u7b49\uff0c\u540c\u952e\u4e0d\u540c\u5185\u5bb9\u62d2\u7edd\u3002",
            "\u5931\u8d25\u8bf7\u6c42\u4e0d\u4f1a\u5360\u7528\u952e\uff0c\u53ef\u4fee\u6b63\u540e\u91cd\u8bd5\u3002",
            True,
        ),
        (
            "Requests are idempotent. Reject different content with the same key.",
            "Failed requests do not consume the key.",
            True,
        ),
        (
            "Make only successful requests idempotent. Reject different content with the same key.",
            "Failed requests do not consume the key.",
            False,
        ),
        ("Use idempotency keys.", "Failed requests do not consume the key.", False),
        (
            "Idempotent. Reject reuse of the same key with different content.",
            "Invalid input and storage failures do not consume the key.",
            False,
        ),
        (
            "Idempotent. Reject reuse of the same key with different content.",
            "Store the business refusal. Reject different content for this key.",
            False,
        ),
    ],
)
def test_readiness_flags_a_narrower_replay_contract_without_deciding_the_verdict(
    request_text, docs, conflict
):
    gaps = inspect(request_text, docs=docs)
    assert ("request_identity" in gaps) == conflict
    if conflict:
        assert "room/README.md" in gaps["request_identity"]


@pytest.mark.parametrize(
    "fault", ["reconnect", "no_log", "failed", "disabled", "other_entry", "none"]
)
def test_restart_requires_an_executed_named_test_with_real_cli_launches(fault):
    source = SCRIPT
    if fault == "reconnect":
        source = source.replace(
            "subprocess.run([sys.executable, str(APP), 'save'], check=True)", "db.connect()"
        )
    if fault == "other_entry":
        source = source.replace("book.py", "mock.py")
    if fault == "disabled":
        source = source.replace(
            "def test_replay", "@unittest.skip('not ready')\n    def test_replay"
        )
    gaps = inspect(
        "Build a CLI with automated tests for replay after restart.",
        script=source,
        log="" if fault == "no_log" else LOG,
        passes=fault != "failed",
    )
    assert ("process_restart" in gaps) is (fault != "none")


@pytest.mark.parametrize("claim", ["4.535", "4.665"])
def test_readme_measurement_is_compared_to_the_current_receipt(claim):
    gaps = inspect(
        "Supply a README and benchmark 10,000 reservations.",
        docs=f"Latest benchmark: 10,000 reservations in {claim} seconds.",
        stdout="BENCHMARK seed=1213 count=10000 elapsed=4.665 s rate=2143.5/s",
    )
    assert ("readme_measurement" in gaps) is (claim != "4.665")
    assert "workload" not in gaps


def test_a_small_benchmark_cannot_cover_the_requested_input_size():
    gaps = inspect(
        "Measure throughput for 50,000 events.", stdout="Benchmark count=1000 elapsed=0.03 s"
    )
    assert "workload" in gaps


def test_a_serial_replay_is_not_process_competition():
    gaps = inspect("Test two independent processes competing for the same slot.")
    assert "process_competition" in gaps


def test_failed_reschedule_must_check_the_preserved_record():
    gaps = inspect("Test atomic rescheduling and retain the original on failure.")
    assert "atomic_failure" in gaps


def test_narrow_viewport_needs_an_assertion_after_the_correct_resize():
    def browser(width):
        return {
            "browser_scenario": {
                "calls": [
                    {"tool": "browser_resize", "arguments": {"width": width}},
                    {"tool": "browser_click"},
                    {"tool": "browser_verify_text_visible"},
                ]
            }
        }

    request = "Verify the narrow mobile page in a browser."
    assert "narrow" in inspect(request, actions=browser(1024))
    assert "narrow" not in inspect(request, actions=browser(390))


def test_an_error_label_is_not_an_observation_of_preserved_import_data():
    actions = {
        "browser_scenario": {
            "calls": [
                {"tool": "browser_resize", "arguments": {"width": 390}},
                {"tool": "browser_upload"},
                {"tool": "browser_verify_text_visible"},
            ]
        }
    }
    gaps = inspect(
        "Verify in a browser that an invalid import preserves existing data.", actions=actions
    )
    assert "import_protection" in gaps


def test_unrequested_evidence_never_creates_an_additional_obligation():
    assert not inspect("Review the project introduction.")


def test_directory_suffix_does_not_define_the_size_of_a_benchmark():
    gaps = inspect(
        "In sundial-1215c run a throughput benchmark.", stdout="Throughput: 85 operations/s"
    )
    assert "workload" not in gaps


def test_a_test_label_without_an_observed_measurement_is_not_performance_evidence():
    gaps = inspect("Benchmark 10000 requests.", stdout="test_benchmark_10000 ... ok")
    assert "workload" in gaps


def test_unrelated_cli_launches_do_not_hide_a_restart_gap():
    gaps = inspect(
        "Build a CLI. Test replay after restart.",
        script=SCRIPT.replace("replay", "help"),
        log=LOG.replace("replay", "help"),
    )
    assert "process_restart" in gaps


def test_launching_one_child_does_not_establish_process_competition():
    gaps = inspect(
        "Test two independent processes competing for the same slot.",
        script=SCRIPT.replace("subprocess.run", "subprocess.Popen", 1),
    )
    assert "process_competition" in gaps


def test_structured_elapsed_and_throughput_are_checked_against_the_quoted_claim():
    gaps = inspect(
        "Measure throughput for 10000 bookings.",
        stdout="BENCHMARK seed=123 bookings=10000 elapsed_seconds=4.665 bookings_per_second=2143.5",
        docs="Benchmark: 10,000 bookings in 4.535 seconds, 2,205.1/s.",
    )
    assert "readme_measurement" in gaps


def test_two_launches_in_the_executed_race_are_located():
    gaps = inspect(
        "Test two independent processes competing for the same slot.",
        script=SCRIPT.replace(
            "subprocess.run([sys.executable, str(APP), 'save'], check=True)",
            "children = [subprocess.Popen([sys.executable, str(APP)]) for _ in range(2)]",
        ),
    )
    assert "process_competition" not in gaps


def test_an_unexecuted_parallel_method_cannot_cover_a_serial_test():
    gaps = inspect(
        "Test two independent processes competing for the same slot.",
        script=SCRIPT
        + (
            "    def test_skipped(self):\n"
            "        children = [subprocess.Popen([sys.executable]) for _ in range(2)]\n"
        ),
    )
    assert "process_competition" in gaps


@pytest.mark.parametrize(
    "assertions,expected",
    [
        ("self.assertFalse(apply(bad))", True),
        ("self.assertFalse(apply(bad))\n        self.assertFalse(apply(worse))", True),
        ("self.assertNotEqual(a, b)\n        self.assertEqual(a, before)", True),
        ("self.assertFalse(apply(bad))\n        self.assertEqual(load(), before)", False),
        (
            "with self.assertRaises(ValueError):\n            apply(bad)\n"
            "        self.assertTrue(apply(good))",
            False,
        ),
        ("self.assertTrue(apply(good))", True),
    ],
)
def test_recovery_readiness_only_uses_the_current_executed_failure_path(assertions, expected):
    body = (
        "class Checks:\n"
        "    def test_replay(self):\n        " + assertions + "\n"
        "    def test_skipped(self):\n"
        "        self.assertFalse(apply(bad))\n        self.assertTrue(apply(good))\n"
    )
    gaps = readiness_gaps(
        "Update a local ledger.",
        INPUTS,
        {TEST: body},
        {"p": {"id": "p", "status": "exited", "termination_reason": "completed", "exit_code": 0}},
        {"p": ACTION},
        {"p": LOG},
        intent={"verification_risks": ["recovery"]},
    )
    assert ("failure_transition" in gaps) is expected
