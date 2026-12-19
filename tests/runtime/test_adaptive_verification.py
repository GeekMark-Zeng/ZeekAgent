"""Exercise primary verification through real tools, receipts and the delivery gate."""

import hashlib
import json

import pytest
from sqlalchemy import select

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.history import HistoryService


def submission(*, paths=None, scope="documentation", process_ids=None):
    paths = paths or ["guide.md"]
    return {
        "executor": "main",
        "change_scope": scope,
        "reason": "A bounded change with direct evidence and no remaining uncertainty.",
        "report": {
            **report(dependencies=paths),
            "process_ids": process_ids or [],
            "acceptance_items": [
                {
                    "requirement": "The requested change is correct at its actual entry point.",
                    "status": "passed",
                    "evidence": "Inspected the changed content and the supporting source.",
                    "dependency_paths": paths,
                    "process_ids": process_ids or [],
                }
            ],
        },
    }


async def test_document_verification_uses_main_and_releases_one_final_reply(execution, tmp_path):
    session = await configure(execution, tmp_path, checks=[])
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        calls += 1
        assert schema_name(payload) != "VerificationReport"
        if calls == 1:
            return tool_stream(
                [
                    ("write_file", {"path": "guide.md", "content": "A focused guide."}),
                    ("read_file", {"path": "file.txt"}),
                ]
            )
        if calls == 2:
            names = {tool["function"]["name"] for tool in payload.get("tools", [])}
            assert "submit_verification" in names
            return tool_stream([("submit_verification", submission())])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert calls == 3
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.status == "completed"
    assert verify.details["verification_executor"] == "main"
    assert verify.details["reports"]["acceptance"]["report"]["status"] == "passed"
    async with execution[0].database.engine.connect() as connection:
        assert not list(await connection.scalars(select(agent_tasks.c.id)))
    history = await HistoryService(execution[0].database).list_messages(
        session, limit=100, cursor=None, snapshot_cursor=None
    )
    replies = [
        block["text"]
        for message in history.items
        if message["role"] == "assistant"
        for block in message["content_blocks"]
        if block.get("type") == "text"
    ]
    assert replies.count("Hello") == 1


async def test_invalid_primary_receipt_returns_feedback_before_the_main_agent_hands_off(
    execution, tmp_path
):
    session = await configure(execution, tmp_path, checks=[], max_repairs=0)
    calls = 0
    feedback = None

    async def respond(payload):
        nonlocal calls, feedback
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        if schema_name(payload) == "VerificationReport":
            return json_stream({**report("blocked"), "summary": "A real receipt is required."})
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    ("write_file", {"path": "guide.md", "content": "A focused guide."}),
                    ("read_file", {"path": "file.txt"}),
                ]
            )
        if calls == 2:
            return tool_stream(
                [("submit_verification", submission(process_ids=["process_unavailable"]))]
            )
        if calls == 3:
            feedback = next(m for m in reversed(payload["messages"]) if m["role"] == "tool")
            assert "Primary evidence is incomplete" in feedback["content"]
            assert "receipt" in feedback["content"].lower()
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert feedback is not None
    verify = next(phase for phase in reversed(run.phases) if phase.phase == "verify")
    # No repair is allowed and no new evidence exists: another review must not be spent.
    assert verify.details["verification_executor"] == "independent"
    assert verify.details["verification_policy"]["admissions_used"] == 1
    assert verify.details["reports"]["acceptance"]["report"]["status"] == "blocked"


async def test_document_receipt_feedback_allows_source_review_without_reexecuting_checks(
    execution, tmp_path
):
    session = await configure(execution, tmp_path, checks=[])
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        assert schema_name(payload) != "VerificationReport"
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    ("read_file", {"path": "file.txt"}),
                    ("write_file", {"path": "guide.md", "content": "A source-checked guide."}),
                ]
            )
        if calls == 2:
            return tool_stream(
                [("submit_verification", submission(process_ids=["process_unavailable"]))]
            )
        if calls == 3:
            feedback = next(m for m in reversed(payload["messages"]) if m["role"] == "tool")
            assert "do not require process receipts" in feedback["content"]
            assert "browser_verify_expression" not in feedback["content"]
            return tool_stream([("submit_verification", submission())])
        assert calls == 4
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert calls == 4
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["verification_executor"] == "main"
    assert verify.details["reports"]["acceptance"]["report"]["status"] == "passed"
    async with execution[0].database.engine.connect() as connection:
        assert not list(await connection.scalars(select(agent_tasks.c.id)))
    assert (tmp_path / "project" / "guide.md").read_text() == "A source-checked guide."
    assert run.checkpoint_sync == "confirmed"


async def test_changed_inputs_after_submission_still_require_independent_verification(
    execution, tmp_path
):
    session = await configure(execution, tmp_path, checks=[], max_repairs=0)
    calls = 0
    reviewed = []

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        if schema_name(payload) == "VerificationReport":
            reviewed.append(payload)
            return json_stream({**report("blocked"), "summary": "The changed input needs review."})
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    ("write_file", {"path": "guide.md", "content": "Before."}),
                    ("read_file", {"path": "file.txt"}),
                ]
            )
        if calls == 2:
            return tool_stream([("submit_verification", submission())])
        if calls == 3:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "guide.md",
                            "content": "After.",
                            "expected_digest": "sha256:" + hashlib.sha256(b"Before.").hexdigest(),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert reviewed
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["verification_route"]["reasons"] == ["submission_inputs_changed"]
    assert verify.details["reports"]["acceptance"]["report"]["status"] == "blocked"


async def test_local_behavior_uses_one_real_snapshot_test_without_a_verification_worker(
    execution, tmp_path
):
    session = await configure(execution, tmp_path, checks=[])
    root = tmp_path / "project"
    (root / "add.cjs").write_text("module.exports = (a, b) => a - b;\n")
    (root / "add.test.cjs").write_text(
        "const assert = require('node:assert/strict');\n"
        "const add = require('./add.cjs');\n"
        "assert.equal(add(2, 3), 5);\nassert.equal(add(-2, 3), 1);\n"
    )
    original_digest = "sha256:" + hashlib.sha256((root / "add.cjs").read_bytes()).hexdigest()
    calls = 0
    process_id = None

    async def respond(payload):
        nonlocal calls, process_id
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        assert schema_name(payload) != "VerificationReport"
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "add.cjs",
                            "content": "module.exports = (a, b) => a + b;\n",
                            "expected_digest": original_digest,
                        },
                    )
                ]
            )
        if calls == 2:
            return tool_stream(
                [
                    (
                        "run_validation",
                        {
                            "program": "node",
                            "argv": ["--test", "add.test.cjs"],
                            "input_paths": ["add.cjs", "add.test.cjs"],
                        },
                    )
                ]
            )
        if calls == 3:
            message = next(m for m in reversed(payload["messages"]) if m["role"] == "tool")
            value = json.loads(message["content"])
            assert value["exit_code"] == 0, value
            process_id = value["process_id"]
            return tool_stream(
                [
                    (
                        "submit_verification",
                        submission(
                            paths=["add.cjs", "add.test.cjs"],
                            scope="localized",
                            process_ids=[process_id],
                        ),
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert calls == 4
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["verification_executor"] == "main"
    receipt = verify.details["reports"]["acceptance"]["receipts"][0]
    assert receipt["process_id"] == process_id
    assert receipt["execution_origin"] == "implementation"
    processes = await execution[1].processes.list_run(
        run.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(processes.items) == 1


@pytest.mark.parametrize(
    "requirement", ["sensitive_path", "explicit_independent", "unowned_receipt"]
)
async def test_primary_proposal_cannot_waive_independent_requirements(
    execution, tmp_path, requirement
):
    session = await configure(execution, tmp_path, checks=[], max_repairs=0)
    if requirement == "explicit_independent":
        document = json.loads(execution[4].read_text())
        document["settings"]["pipeline"]["intent"] = "always"
        execution[4].write_text(json.dumps(document))
    path = "AGENTS.md" if requirement == "sensitive_path" else "guide.md"
    calls = 0
    checks = 0

    async def respond(payload):
        nonlocal calls, checks
        if schema_name(payload) == "IntentDecision":
            return json_stream(
                {
                    **decision("question"),
                    "independent_verification": requirement == "explicit_independent",
                }
            )
        if schema_name(payload) == "VerificationReport":
            checks += 1
            return json_stream({**report("blocked"), "summary": "Independent evidence is pending."})
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    ("write_file", {"path": path, "content": "Use English source comments."}),
                    ("read_file", {"path": "file.txt"}),
                ]
            )
        if calls == 2:
            if requirement in {"sensitive_path", "explicit_independent"}:
                names = {tool["function"]["name"] for tool in payload.get("tools", [])}
                assert "submit_verification" not in names
            return tool_stream(
                [
                    (
                        "submit_verification",
                        submission(
                            paths=[path],
                            process_ids=["process_unowned"]
                            if requirement == "unowned_receipt"
                            else [],
                        ),
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert checks
    verify = next(phase for phase in reversed(run.phases) if phase.phase == "verify")
    # An unchanged blocked review cannot be retried merely to exhaust the policy allowance.
    assert verify.details["verification_executor"] == "independent"
    assert verify.details["verification_policy"]["admissions_used"] == 1
    expected = {
        "sensitive_path": "sensitive_inputs_changed",
        "explicit_independent": "required_independent_review",
        "unowned_receipt": "no_main_submission",
    }
    assert expected[requirement] in verify.details["verification_route"]["reasons"]
    assert verify.details["reports"]["acceptance"]["report"]["status"] == "blocked"


async def test_explicit_project_checks_are_not_replaced_by_primary_verification(
    execution, tmp_path
):
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "required-review",
                "stage": "review",
                "instructions": "Review the changed guide.",
            }
        ],
        max_repairs=0,
    )
    calls = 0
    checked = False

    async def respond(payload):
        nonlocal calls, checked
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        if schema_name(payload) == "VerificationReport":
            checked = True
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(report(dependencies=["guide.md"]))
        names = {tool["function"]["name"] for tool in payload.get("tools", [])}
        assert "submit_verification" not in names
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "A guide."})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert checked
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["required_checks"] == ["required-review"]
    assert verify.details["reports"]["required-review"]["report"]["status"] == "passed"


async def test_command_only_configuration_cannot_waive_explicit_independent_review(
    execution, tmp_path
):
    session = await configure(
        execution,
        tmp_path,
        max_repairs=0,
        checks=[
            {
                "name": "syntax",
                "executor": "command",
                "stage": "test",
                "instructions": "Check Node availability.",
                "command": {"program": "node", "argv": ["--version"]},
            }
        ],
    )
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream({**decision("question"), "independent_verification": True})
        if schema_name(payload) == "VerificationReport":
            return json_stream({**report("blocked"), "summary": "Independent evidence is pending."})
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "A guide."})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert set(verify.details["required_checks"]) == {"syntax", "safety_review_1"}
    assert verify.details["reports"]["safety_review_1"]["report"]["status"] == "blocked"
