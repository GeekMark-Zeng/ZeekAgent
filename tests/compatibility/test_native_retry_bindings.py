"""Bind retry coverage to the native Windows observations of a packaged Python CLI."""

import hashlib

import pytest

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


def submit(review, process, *, files=FILES, by_id=False):
    item = review["assigned"][0]
    result = "The saved decision survived the counter change and a conflicting key failed."

    def witness(row, methods, **ids):
        return dict(
            **ids,
            requirement=row["requirement"],
            evidence=result,
            status="passed",
            evidence_kind="execution",
            dependency_paths=files,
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
    if by_id:
        for claim in claims:
            del claim["requirement"]
    return response(
        tool="submit_verification",
        name="checked",
        status="passed",
        summary=result,
        findings=[],
        dependency_paths=files,
        affected_paths=[path for path in files if path != TEST],
        process_ids=[process],
        acceptance_items=claims,
    )


@pytest.mark.parametrize("by_id", [False, True], ids=["explicit", "frozen_id"])
def test_review_uses_the_same_keyed_launch_requirements_as_the_final_verdict(tmp_path, by_id):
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
            return submit(review, receipt["process_id"], by_id=by_id)
        if writes:
            path = writes.pop(0)
            return response(
                tool="write_file", name="save" + str(len(writes)), path=path, content=SOURCES[path]
            )
        return response("The counter is ready for review.")

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client, REQUEST, project, harness_mode="standard", permission_level="workspace_full"
        )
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


@pytest.mark.parametrize("stage", ["first_handoff", "after_repair", "new_package", "tests_only"])
def test_independent_review_freezes_the_first_observed_cli(tmp_path, stage):
    delayed = stage in {"after_repair", "new_package"}
    script = "counter/launch.py"
    entry = ENTRY if stage == "new_package" else script
    suite = SUITE.replace("__main__.py", entry.split("/")[-1])
    project = tmp_path / "project"
    (project / TEST).parent.mkdir(parents=True)
    request = REQUEST
    incomplete = "raise SystemExit(1)\n"
    sources = {script: incomplete if delayed else SOURCES[ENTRY], LIBRARY: SOURCES[LIBRARY]}
    if stage == "tests_only":
        request = "Test the existing idempotent Python CLI that rejects changes under the same key."
        for path, source in sources.items():
            (project / path).write_bytes(source.encode())
        sources = {TEST: suite}
    else:
        (project / TEST).write_bytes(suite.encode())
    repaired = []
    observed = []
    reviews = []
    files = [script, LIBRARY, TEST]

    def exchange(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            review = assignment(data)
            if delayed and not repaired:
                if not (records := _tool_messages(data)):
                    return response(tool="read_file", name="inspect", path=script)
                assert records[-1]["text"] == incomplete
                reviews.append(review)
                row = review["assigned"][0]
                finding = "The program exits before reading any request."
                return response(
                    tool="submit_verification",
                    name="defect",
                    status="failed",
                    summary=finding,
                    findings=[finding],
                    dependency_paths=[script],
                    affected_paths=[script],
                    process_ids=[],
                    acceptance_items=[
                        dict(
                            criterion_id=row["criterion_id"],
                            source_passage_ids=[row["label"]],
                            requirement=row["requirement"],
                            status="failed",
                            failure_origin="product",
                            evidence_kind="inspection",
                            evidence=finding,
                            dependency_paths=[script],
                        )
                    ],
                )
            reviews.append(review)
            if review.get("entry") != entry or not review.get("keyed_retries"):
                return response(tool="report_missing_evidence", reason="Missing CLI assignment.")
            return submit(review, observed[0]["process_id"], files=files)
        if sources:
            path, content = sources.popitem()
            return response(
                tool="write_file",
                name="publish" if repaired else "save" + str(len(sources)),
                path=path,
                content=content,
            )
        if delayed and not repaired:
            if not reviews:
                return response("The first draft is ready.")
            repaired.append(True)
            if stage == "new_package":
                sources[entry] = "import launch\n"
                files.insert(0, entry)
            return response(
                tool="edit_file",
                name="repair",
                path=script,
                expected_digest="sha256:" + hashlib.sha256(incomplete.encode()).hexdigest(),
                edits=[{"old_text": incomplete, "new_text": SOURCES[ENTRY]}],
            )
        if not observed:
            if not (steps := [r for r in _tool_messages(data) if "exit_code" in r]):
                return response(
                    tool="run_validation",
                    name="check",
                    program="python",
                    argv=["-B", "-m", "unittest", "discover", "-s", "counter/tests", "-v"],
                    input_paths=files,
                )
            observed.extend(steps)
        return response("The counter is ready for review.")

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client, request, project, harness_mode="standard", permission_level="workspace_full"
        )
        run = resource(client, run_path(session), FINAL, seconds=24)
    if stage == "tests_only":
        assert (project / script).read_bytes() == SOURCES[ENTRY].encode()
        assert (project / LIBRARY).read_bytes() == SOURCES[LIBRARY].encode()
        assert (project / TEST).read_bytes() == suite.encode()
    assert len(observed) == 1 and observed[0]["exit_code"] == 0
    if delayed:
        assert reviews[0].get("entry") is None
    assert reviews and reviews[-1].get("entry") == entry
    assert all(r["keyed_retries"]["minimum_cli_launches_per_method"] == 2 for r in reviews)
    assert report(run)["status"] == "passed", report(run)
    assert report(run)["repair_count"] == int(delayed)
    assert len(reviews) == 1 + int(delayed)
