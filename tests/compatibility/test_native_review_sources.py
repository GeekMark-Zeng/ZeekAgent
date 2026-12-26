"""The reviewer sees actual source-bound selectors, even for checks it just executed."""

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_process import pytestmark as pytestmark
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

SUITE = """import unittest

class Amount(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(int("0"), 0)
"""


def inspect(tmp_path, argv):
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_amount.py").write_bytes(SUITE.encode())
    received = []

    def answer(request):
        if scope := _scope_request(request):
            return scope
        if not reviewer(request):
            return response("Please check the boundary.")
        if not (outputs := _tool_messages(request)):
            return response(
                tool="run_validation",
                name="verify",
                program="python",
                argv=argv,
                input_paths=["test_amount.py"],
            )
        received.append(outputs[-1])
        return response(tool="report_missing_evidence", reason="The other boundary is missing.")

    with local_model(route(answer)) as (endpoint, _), native_client(tmp_path / "service") as client:
        provider(client, endpoint, tools=True)
        first = begin(
            client,
            "Run and verify both numeric boundary tests.",
            project,
            verification_strategy="goal",
        )
        run = resource(client, run_path(first), FINAL, seconds=24)
    assert received, (run["status"], run.get("reason"))
    assert report(run)["status"] == "blocked"
    assert received[0].get("exit_code") == 0, received[0]
    return received[0]


def test_a_newly_issued_check_immediately_offers_its_own_source_reference(tmp_path):
    outcome = inspect(tmp_path, ["-B", "-m", "unittest", "-v"])
    available = outcome.get("verification") or {}
    assert available.get("process_id") == outcome["process_id"]
    assert list(available["assertion_refs"].values()) == [
        {"test_name": "test_amount.Amount.test_zero", "test_path": "test_amount.py"}
    ]


def test_an_inline_probe_is_a_receipt_even_if_its_output_matches_a_real_test(tmp_path):
    command = 'import sys;print("test_zero (test_amount.Amount.test_zero) ... ok",file=sys.stderr)'
    outcome = inspect(tmp_path, ["-B", "-c", command])
    available = outcome.get("verification") or {}
    assert available.get("receipt_only") is True and not available.get("assertion_refs")
    assert "test file" in available["reason"].lower()
