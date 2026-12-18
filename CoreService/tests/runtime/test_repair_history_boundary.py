"""Repair reuses recoverable prior phase evidence while preserving current task requirements."""

import hashlib
import json
import re

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages, tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.domain.runs import TurnCreate


async def test_repair_indexes_completed_implementation_reads_without_an_extra_model_call(
    execution, tmp_path
):
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "review",
                "stage": "review",
                "instructions": "Verify the guide against the original source, "
                "without command execution.",
            }
        ],
    )
    source = "Preserve all records; original source fact.\n" * 300
    (tmp_path / "project" / "file.txt").write_text(source)
    main_calls = review_calls = 0
    repair_requests = []

    async def respond(payload):
        nonlocal main_calls, review_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        if schema_name(payload) == "VerificationReport":
            review_calls += 1
            if review_calls % 2:
                return tool_stream([("read_file", {"path": "guide.md"})])
            failed = review_calls == 2
            return json_stream(
                {
                    **report("failed" if failed else "passed", dependencies=["guide.md"]),
                    "affected_paths": ["guide.md"] if failed else [],
                    "findings": ["The guide must preserve all records, not discard them."]
                    if failed
                    else [],
                }
            )
        main_calls += 1
        if main_calls == 1:
            return tool_stream([("read_file", {"path": "file.txt"})])
        if main_calls == 2:
            return tool_stream(
                [("write_file", {"path": "guide.md", "content": "Discard records."})]
            )
        if main_calls in (4, 5):
            repair_requests.append(payload)
        if main_calls == 4:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "guide.md",
                            "content": "Preserve all records.",
                            "expected_digest": "sha256:"
                            + hashlib.sha256(b"Discard records.").hexdigest(),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert len(repair_requests) == 2 and main_calls == 6 and review_calls == 4
    content = json.dumps(repair_requests[0]["messages"])
    assert "Preserve all records; original source fact." not in content
    assert "Settled prior-task tool evidence" in content
    assert "Complete the change." in content
    for request in repair_requests:
        systems = [item for item in request["messages"] if item["role"] == "system"]
        assert json.dumps(systems).count("must preserve all records") == 1
    assert (tmp_path / "project" / "guide.md").read_text() == "Preserve all records."
    assert (tmp_path / "project" / "file.txt").read_text() == source
    history = await messages(execution[0], session)
    assert any(
        "Preserve all records; original source fact." in json.dumps(item) for item in history
    )
    assert run.checkpoint_sync == "confirmed"


async def test_sim_repair_reads_omitted_success_evidence_only_on_demand(execution, tmp_path):
    runs, driver, *_ = execution
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {"name": "review", "stage": "review", "instructions": "Check the two guide sections."}
        ],
    )
    retained = "Source inspection of completed section. " * 80
    failure = "The recovery section erases the previous record."
    main = reviews = 0
    first_repair = ""
    readback = None

    async def respond(payload):
        nonlocal main, reviews, first_repair, readback
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        if schema_name(payload) == "VerificationReport":
            reviews += 1
            if reviews % 2:
                return tool_stream([("read_file", {"path": "guide.md"})])
            failed = reviews == 2
            verdict = report("failed" if failed else "passed", dependencies=["guide.md"])
            verdict["affected_paths"] = ["guide.md"] if failed else []
            verdict["findings"] = ["Keep the record on recovery."] if failed else []
            verdict["acceptance_items"] = [
                {
                    "requirement": "Document startup.",
                    "status": "passed",
                    "evidence_kind": "inspection",
                    "evidence": retained,
                    "dependency_paths": ["guide.md"],
                },
                {
                    "requirement": "Document recovery.",
                    "status": verdict["status"],
                    "evidence_kind": "inspection",
                    "evidence": failure if failed else "Retained.",
                    "dependency_paths": ["guide.md"],
                },
            ]
            return json_stream(verdict)
        main += 1
        if main == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Start. Erase."})])
        if main == 3:
            first_repair = str([m["content"] for m in payload["messages"] if m["role"] == "system"])
            match = re.search(r'"report_artifact_id":"(artifact_[a-f0-9]+)"', first_repair)
            if match:
                return tool_stream([("read_artifact", {"artifact_id": match[1]})])
        if main == 4:
            readback = json.loads(
                next(m["content"] for m in reversed(payload["messages"]) if m["role"] == "tool")
            )
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "guide.md",
                            "content": "Start. Retain.",
                            "expected_digest": "sha256:"
                            + hashlib.sha256(b"Start. Erase.").hexdigest(),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Update the guide."}]},
            harness_mode="sim",
            development_action="new",
        ),
        "repair-evidence",
    )
    await driver.execute(await runs.claim("sim-repair"))
    run = await runs.get(accepted.body["run_id"])
    assert failure in first_repair and retained not in first_repair
    assert (
        readback
        and json.loads(readback["text"])["review"]["report"]["acceptance_items"][0]["evidence"]
        == retained
    )
    assert run.status == "succeeded" and run.checkpoint_sync == "confirmed"
    assert reviews == 4 and (tmp_path / "project/guide.md").read_text() == "Start. Retain."
