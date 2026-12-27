"""Only actual requests and observed effects should select formal verification."""

import os
from threading import Event

import pytest

from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_acceptance import assignment, report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_managed_replay import reviewed_replay
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the Windows service.",
)


def conversation(
    tmp_path, text, *, mode="standard", strategy="standard", operation=None, steer=None
):
    project = tmp_path / "project"
    project.mkdir()
    (project / "README.md").write_bytes(b"old")
    reviews = []
    observations = []
    waiting, proceed = Event(), Event()

    def exchange(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            reviews.append(assignment(data)["assigned"])
            return response(tool="report_missing_evidence", reason="No proof of completion.")
        if steer and not waiting.is_set():
            waiting.set()
            assert proceed.wait(15)
        seen = _tool_messages(data)
        if not seen and operation == "read":
            return response(tool="read_file", name="inspect", path="README.md")
        if not seen and operation == "write":
            return response(tool="write_file", name="create", path="result.md", content="Updated.")
        observations.extend(seen)
        return response("Here is my answer.")

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client,
            text,
            project,
            harness_mode=mode,
            verification_strategy=strategy,
            permission_level="workspace_full"
            if operation in {"write", "omit"}
            else "workspace_readonly",
        )
        path = run_path(session)
        if steer:
            try:
                assert waiting.wait(15)
                current = resource(client, path)
                post(
                    client,
                    path + "/inputs",
                    {
                        "kind": "steer",
                        "expected_generation": current["generation"],
                        "input": {"content_blocks": [{"type": "text", "text": steer}]},
                    },
                    status=202,
                    headers={"If-Match": f'"{current["version"]}"'},
                )
            finally:
                proceed.set()
        run = resource(client, path, FINAL, seconds=20)
    if operation == "read":
        assert observations[0]["text"] == "old"
    if operation == "write":
        assert (project / "result.md").read_bytes() == b"Updated."
    assert (project / "README.md").read_bytes() == b"old"
    phases = {entry["phase"]: entry for entry in run["phases"]}
    return run, phases["intent"]["details"]["verification_required"], reviews


@pytest.mark.parametrize(
    "text, execution",
    [
        ("Review the fixture.", False),
        ("Prepare a workflow protocol check.", False),
        ("Read README.md.", False),
        ("Compare README.md and guide.md.", False),
        ("Check the guide in docs/test/README.md.", False),
        ("Inspect docs/test/README.md and run the tests.", True),
    ],
)
def test_the_initial_intent_records_the_actual_user_directive(tmp_path, text, execution):
    run, required, reviews = conversation(tmp_path, text, mode="standard")
    assert required is True, (run["status"], reviews)
    assert run["status"] == "failed"
    assert report(run)["status"] == "blocked"
    assert reviews[0][0]["requirement"] == text
    assert reviews[0][0]["requires_execution"] is execution


@pytest.mark.parametrize(
    "text",
    [
        'In README.md, replace "old" with "new".',
        "\u521b\u5efa guide.md\uff0c\u5185\u5bb9\u4e3a\u201chello\u201d\u3002",
    ],
)
def test_a_text_only_reply_cannot_complete_an_explicit_change(tmp_path, text):
    run, required, reviews = conversation(tmp_path, text, operation="omit")
    assert run["status"] == "failed"
    assert required is True and reviews
    assert report(run)["status"] == "blocked"


@pytest.mark.parametrize(
    "text",
    [
        "What is a unit test?",
        "How does code review work?",
        r'Which directory contains "C:\notes\review\test.txt"?',
        "Which directory contains docs/review/test.md?",
        "\u5355\u5143\u6d4b\u8bd5\u662f\u4ec0\u4e48\uff1f",
    ],
)
def test_questions_and_paths_do_not_ask_for_execution_or_inspection(tmp_path, text):
    run, required, reviews = conversation(tmp_path, text)
    assert not reviews
    assert required is False and run["status"] == "succeeded"


def test_a_change_request_added_after_intake_requires_verification(tmp_path):
    first = "Which draft is current?"
    extra = 'In README.md, replace "old" with "new".'
    run, required, reviews = conversation(tmp_path, first, operation="omit", steer=extra)
    assert required is False
    assert run["status"] == "failed", run.get("reason")
    assert [item["requirement"] for item in reviews[0]] == [first, extra]
    assert report(run)["status"] == "blocked"


def test_reading_a_file_after_a_plain_question_still_requires_evidence(tmp_path):
    run, required, reviews = conversation(tmp_path, "Which rule applies?", operation="read")
    assert required is False and reviews
    assert run["status"] == "failed" and report(run)["status"] == "blocked"


def test_goal_still_requires_review_after_a_simple_read(tmp_path):
    run, required, reviews = conversation(
        tmp_path, "Read README.md.", strategy="goal", operation="read"
    )
    assert required is True and reviews
    assert run["status"] == "failed" and report(run)["status"] == "blocked"


def test_a_real_write_after_a_plain_question_requires_a_later_check(tmp_path):
    run, required, reviews = conversation(tmp_path, "What is a unit test?", operation="write")
    assert required is False
    assert reviews and run["status"] == "failed" and report(run)["status"] == "blocked"


@pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_WINDOWS") != "1", reason="Requires the execution broker."
)
@pytest.mark.parametrize("mode", ["standard", "sim"])
def test_replaying_an_executed_check_keeps_its_obligation_without_repeating_it(tmp_path, mode):
    project = tmp_path / "project"
    project.mkdir()
    (project / "probe.py").write_bytes(b"print('ready')\n")
    waiting, proceed, replaying = Event(), Event(), Event()
    commands = []

    def exchange(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            return response(tool="report_missing_evidence", reason="No further proof.")
        if replaying.is_set():
            return response("The earlier probe printed ready.")
        seen = _tool_messages(data)
        if not seen:
            return response(
                tool="run_validation" if mode == "standard" else "run",
                name="probe",
                program="python",
                argv=["-B", "probe.py"],
                input_paths=["probe.py"],
            )
        commands.extend(seen)
        waiting.set()
        assert proceed.wait(16)
        return response("The probe printed ready.")

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(client, "What does the sample print?", project, harness_mode=mode)
        try:
            assert waiting.wait(16)
            (receipt,) = commands
            assert receipt.get("exit_code") == 0, receipt
            points = resource(client, f"/sessions/{session['session']['id']}/checkpoints")["items"]
        finally:
            proceed.set()
        initial = resource(client, run_path(session), FINAL)
        expected = "failed" if mode == "standard" else "succeeded"
        assert initial["status"] == expected
        replaying.set()
        accepted = reviewed_replay(client, initial, points[0])
        replay = resource(client, f"/runs/{accepted['run_id']}", FINAL)
        assert replay["status"] == expected, replay.get("reason")
        assert not resource(client, f"/runs/{accepted['run_id']}/processes")["items"]
        intent = next(p for p in replay["phases"] if p["phase"] == "intent")
        assert intent["details"]["verification_required"] is (mode == "standard")
        if mode == "standard":
            assert report(replay)["status"] == "blocked"
        else:
            assert (
                next(p for p in replay["phases"] if p["phase"] == "verify")["status"] == "skipped"
            )
