"""Service-managed async verifiers retain schema failures and inspect the final tree."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.application.resources import ResourceService
from zeekagent.domain.resources import SessionPatch
from zeekagent.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.persistence.blobs import content_digest


@pytest.mark.parametrize("malformed", [False, True])
async def test_ultrabuild_verifier_has_a_durable_identity_without_weakening_report_validation(
    execution, tmp_path, malformed
):
    session = await configure(execution, tmp_path)
    resources = ResourceService(execution[0].database)
    current = await resources.get_session(session)
    await resources.update_session(session, SessionPatch(mode="ultrabuild"), current.version)
    document = json.loads(execution[4].read_text())
    document["settings"]["pipeline"]["verification"]["max_repairs"] = 0
    execution[4].write_text(json.dumps(document))
    calls = 0

    async def respond(payload):
        nonlocal calls
        if (
            payload.get("response_format", {}).get("json_schema", {}).get("name")
            == "IntentDecision"
        ):
            return json_stream(decision())
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Current guide"})])
        if schema_name(payload) == "VerificationReport":
            if malformed:
                return chat_stream().replace("Hello", "A Markdown report instead of valid data")
            if not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            assert "Current guide" in str(payload["messages"])
            return json_stream(report(dependencies=["guide.md"]))
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == ("waiting_input" if malformed else "succeeded")
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    assert len(tasks) == (2 if malformed else 1)
    assert all(task.managed_by == "verification" for task in tasks)
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    observed = verify.details["reports"]["review"]
    assert observed["report"]["status"] == ("blocked" if malformed else "passed")
    assert observed["invocation_id"] in {task.invocation_id for task in tasks}
    assert len(
        [payload for payload in execution[3] if schema_name(payload) == "VerificationReport"]
    ) == (6 if malformed else 2)


@pytest.mark.parametrize("consultation", [False, True])
async def test_repair_rejects_manual_check_restart_and_reverification_reads_fresh_files(
    execution, tmp_path, consultation
):
    from sqlalchemy import select

    from zeekagent.persistence.agent_task_tables import agent_tasks

    session = await configure(
        execution,
        tmp_path,
        mode="ultrabuild",
        max_repairs=1,
        checks=[
            {
                "name": "review",
                "stage": "review",
                "instructions": "Inspect the guide's demonstrated behavior.",
            }
        ],
    )
    reviews = 0
    main_calls = 0
    repair_step = 0
    original = None

    async def respond(payload):
        nonlocal reviews, main_calls, repair_step, original
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            results = [m for m in payload["messages"] if m["role"] == "tool"]
            if not results:
                return tool_stream([("read_file", {"path": "guide.md"})])
            assert ("Broken guide" if reviews == 0 else "Correct guide") in str(results)
            reviews += 1
            value = report("failed" if reviews == 1 else "passed", dependencies=["guide.md"])
            value["affected_paths"] = ["guide.md"] if reviews == 1 else []
            return json_stream(value)
        main_calls += 1
        if main_calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Broken guide"})])
        if reviews == 1 and repair_step == 0:
            async with execution[0].database.engine.connect() as connection:
                development = await connection.scalar(select(agent_tasks.c.development_id))
            (original,) = await AgentTaskRepository(execution[0].database, development).list()
            repair_step = 1
            if consultation:
                return tool_stream(
                    [
                        (
                            "start_agent_task",
                            {
                                "task": "Inspect the guide's demonstrated behavior.",
                                "acceptance_criteria": ["Check the guide again."],
                                "title": "Inspect the same behavior again",
                                "purpose": "verification",
                            },
                        )
                    ]
                )
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": original.id,
                            "expected_revision": original.revision,
                            "action": "resume",
                            "message": "Review the current files again.",
                        },
                    )
                ]
            )
        if reviews == 1 and repair_step == 1:
            feedback = "already owns" if consultation else "fresh snapshot"
            assert feedback in str(payload["messages"])
            repair_step = 2
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "guide.md",
                            "content": "Correct guide",
                            "expected_digest": content_digest(b"Broken guide"),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.phases
    assert reviews == 2 and repair_step == 2
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    assert len(tasks) == 2
    assert original is not None
    assert next(task for task in tasks if task.id == original.id) == original
    assert len({task.baseline_snapshot_id for task in tasks}) == 2
    assert all(task.managed_by == "verification" and task.status == "succeeded" for task in tasks)
    assert all(task.execution_epoch == 1 for task in tasks)
