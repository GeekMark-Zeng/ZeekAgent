"""Bind retry coverage to the native Windows observations of a packaged Python CLI."""

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import assignment, report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_process import pytestmark as pytestmark
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

ENTRY = "counter/__main__.py"
LIBRARY = "counter/states.py"
TEST = "counter/tests/test_counter.py"
FILES = [ENTRY, LIBRARY, TEST]
REQUEST = "Implement an idempotent CLI that refuses changed payloads under the same key."
SOURCES = {
    ENTRY: """import sys
from states import add

print(add(*sys.argv[1:]))
""",
    LIBRARY: """import json
from pathlib import Path

def add(directory, key, change):
    path = Path(directory) / 'state.json'
    data = json.loads(path.read_text()) if path.exists() else {'value': 0, 'results': {}}
    if key in data['results']:
        original, outcome = data['results'][key]
        return outcome if original == change else 'conflict'
    if change not in ('1', '-1'):
        return 'invalid'
    value = data['value'] + int(change)
    result = 'refused' if value < 0 else str(value)
    data['value'] = max(0, value)
    data['results'][key] = [change, result]
    path.write_text(json.dumps(data))
    return result
""",
}
SUITE = """import json, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / '__main__.py'
PYTHON = sys.executable

def launch(*args):
    return subprocess.run([PYTHON, str(CLI), *args], cwd=ROOT, capture_output=True, check=True)

class Counter(unittest.TestCase):
    def setUp(self):
        fresh = tempfile.TemporaryDirectory()
        self.addCleanup(fresh.cleanup)
        self.temp = fresh.name

    def invoke(self, *args):
        return launch(self.temp, *args)

    def total(self):
        return json.loads((Path(self.temp) / 'state.json').read_text())['value']

    def test_success(self):
        self.assertEqual(self.invoke('a', '1').stdout.strip(), b'1')
        self.assertEqual(self.invoke('b', '1').stdout.strip(), b'2')
        self.assertEqual(self.invoke('a', '1').stdout.strip(), b'1')
        self.assertEqual(self.invoke('a', '-1').stdout.strip(), b'conflict')
        self.assertEqual(self.total(), 2)

    def test_refusal(self):
        self.assertEqual(self.invoke('a', '-1').stdout.strip(), b'refused')
        self.assertEqual(self.invoke('b', '1').stdout.strip(), b'1')
        self.assertEqual(self.invoke('a', '-1').stdout.strip(), b'refused')
        self.assertEqual(self.invoke('a', '1').stdout.strip(), b'conflict')
        self.assertEqual(self.total(), 1)

    def test_types(self):
        self.assertEqual(self.invoke('a', 'true').stdout.strip(), b'invalid')
        self.assertEqual(self.invoke('a', '1').stdout.strip(), b'1')

    def test_identity(self):
        self.assertEqual(self.invoke('a', '1').stdout.strip(), b'1')
        self.assertEqual(self.invoke('a', '-1').stdout.strip(), b'conflict')

    def test_links(self):
        self.invoke('a', '1')
        self.invoke('a', '1')
        self.assertEqual(self.total(), 1)

    def test_boundary(self):
        self.invoke('a', '1')
        self.invoke('b', '-1')
        self.assertEqual(self.total(), 0)

    def test_recovery(self):
        self.assertEqual(self.invoke('bad', '-1').stdout.strip(), b'refused')
        self.assertEqual(self.invoke('a', '1').stdout.strip(), b'1')
        self.assertEqual(self.total(), 1)
"""


def submit(review, process):
    item = review["assigned"][0]
    result = "The saved decision survived the counter change and a conflicting key failed."

    def witness(row, methods, **ids):
        return dict(
            **ids,
            requirement=row["requirement"],
            evidence=result,
            status="passed",
            evidence_kind="execution",
            dependency_paths=FILES,
            process_ids=[process],
            scenario=dict(
                given="A counter with a persisted decision log.",
                when="Submit requests to the packaged CLI.",
                then="Decisions agree with the expected totals.",
                observed=result,
                oracle="Every successful unique addition changes the counter exactly once.",
                assertions=[
                    dict(
                        process_id=process,
                        test_path=TEST,
                        test_name="test_counter.Counter.test_" + m,
                    )
                    for m in methods
                ],
            ),
        )

    methods = {
        "input_types": "types",
        "entity_identity": "identity",
        "relationship_integrity": "links",
        "accepted_transition": "boundary",
        "failure_recovery": "recovery",
    }
    claims = [
        witness(row, ["success", "refusal"], criterion_id=row["id"]) for row in review["checks"]
    ]
    for row in claims:
        if row["criterion_id"] == item["criterion_id"]:
            row["source_passage_ids"] = [item["label"]]
    for row in review["coverage"]:
        claims.append(witness(row, [methods[row["id"]]], coverage_id=row["id"]))
    return response(
        tool="submit_verification",
        name="checked",
        status="passed",
        summary=result,
        findings=[],
        dependency_paths=FILES,
        affected_paths=[ENTRY, LIBRARY],
        process_ids=[process],
        acceptance_items=claims,
    )


def test_review_uses_the_same_keyed_launch_requirements_as_the_final_verdict(tmp_path):
    project = tmp_path / "project"
    (project / TEST).parent.mkdir(parents=True)
    (project / TEST).write_bytes(SUITE.encode())
    plans = []
    receipts = []
    writes = list(SOURCES)

    def exchange(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            review = assignment(data)
            if data["messages"][-1]["role"] != "tool":
                plans.append(review)
                return response(
                    tool="run_validation",
                    name="check",
                    program="python",
                    argv=["-B", "-m", "unittest", "discover", "-s", "counter/tests", "-v"],
                    input_paths=FILES,
                )
            receipt = _tool_messages(data)[-1]
            receipts.append(receipt)
            if receipt.get("exit_code") != 0 or not review.get("keyed_retries"):
                return response(tool="report_missing_evidence", reason="Missing replay evidence.")
            return submit(review, receipt["process_id"])
        if writes:
            path = writes.pop(0)
            return response(
                tool="write", name="save" + str(len(writes)), path=path, content=SOURCES[path]
            )
        return response("The counter is ready for review.")

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(client, REQUEST, project, permission_level="workspace_full")
        run = resource(client, run_path(session), FINAL, seconds=24)
    assert len(plans) == 1 and plans[0]["entry"] == ENTRY, (run["status"], len(plans))
    rule = plans[0]["keyed_retries"]
    assert rule["criteria"] == [plans[0]["assigned"][0]["criterion_id"]]
    assert rule["minimum_distinct_assertions"] == rule["minimum_cli_launches_per_method"] == 2
    (receipt,) = receipts
    assert receipt["exit_code"] == 0, receipt
    verdict = report(run)
    assert verdict["status"] == "passed", verdict
    assert verdict["repair_count"] == 0
    assert (project / TEST).read_bytes() == SUITE.encode()
