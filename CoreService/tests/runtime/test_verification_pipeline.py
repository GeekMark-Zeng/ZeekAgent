"""Verify real pipeline delegation, file scopes, and decisions through the public run services."""

import json
from pathlib import Path

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_skills import system_text
from tests.runtime.test_verification_graph import report
from zeekagent.domain.runs import TurnCreate
from zeekagent.persistence.blobs import content_digest


def schema_name(payload):
    return payload.get("response_format", {}).get("json_schema", {}).get("name") or next(
        (
            item["function"]["name"]
            for item in payload.get("tools", [])
            if item["function"]["name"] == "VerificationReport"
        ),
        None,
    )


async def configure(execution, tmp_path, *, checks=None):
    _, _, _, _, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    document["settings"]["pipeline"] = {
        "intent": "off",
        "verification": {"enabled": True, **({"checks": checks} if checks else {})},
    }
    path.write_text(json.dumps(document))
    return session


async def start(execution, session):
    runs, driver, *_ = execution
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Complete the change."}]}),
        "verification",
    )
    await driver.execute(await runs.claim("verify"))
    return await runs.get(accepted.body["run_id"])


@pytest.mark.parametrize("enabled", [True, False])
async def test_main_agent_is_told_when_the_service_owns_followup_verification(
    execution, tmp_path, enabled
):
    session = await configure(execution, tmp_path)
    document = json.loads(execution[4].read_text())
    document["settings"]["pipeline"]["verification"]["enabled"] = enabled
    execution[4].write_text(json.dumps(document))
    run = await start(execution, session)
    assert run.status == "succeeded"
    prompt = system_text(execution[3][0])
    assert ("service schedules the configured verification checks" in prompt) is enabled


@pytest.mark.parametrize("native", [True, False])
async def test_document_change_runs_a_real_readonly_reviewer_and_publishes_snapshot_evidence(
    execution, tmp_path, native
):
    session = await configure(execution, tmp_path)
    configuration = json.loads(execution[4].read_text())
    configuration["providers"]["test"]["definition"]["model_profiles"][0]["structured_output"] = (
        native
    )
    execution[4].write_text(json.dumps(configuration))
    calls = 0

    async def respond(payload):
        nonlocal calls
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Updated guide."})])
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            value = report(dependencies=["guide.md"])
            return json_stream(value) if native else tool_stream([("VerificationReport", value)])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.status == "completed"
    evidence = verify.details["reports"]["review"]
    assert evidence["report"]["status"] == "passed"
    assert evidence["snapshot"]["snapshot_id"]
    assert evidence["configuration_digest"] == run.config_digest
    assert calls == 5
    assert "tools" not in execution[3][-1]
    if not native:
        from zeekagent.application.history import HistoryService

        records = await HistoryService(execution[0].database).list_messages(
            session,
            invocation_id=evidence["invocation_id"],
            role="tool",
            limit=50,
            cursor=None,
            snapshot_cursor=None,
        )
        assert any(
            block["tool_name"] == "VerificationReport"
            for message in records.items
            for block in message["content_blocks"]
        )


async def test_model_claim_of_passing_tests_without_a_process_receipt_waits_for_a_decision(
    execution, tmp_path
):
    session = await configure(execution, tmp_path)
    calls = 0

    async def respond(payload):
        nonlocal calls
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "value = 1\n"})])
        if schema_name(payload) == "VerificationReport":
            return json_stream(report())
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "waiting_input"
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.status == "failed"
    assert verify.details["reports"]["tests"]["report"]["status"] == "blocked"
    assert "process receipt" in verify.details["reports"]["tests"]["report"]["summary"]
    assert not any(phase.phase == "fix" and phase.status == "completed" for phase in run.phases)
    from zeekagent.application.run_collections import RunCollectionService
    from zeekagent.application.run_continuations import RunContinuationService
    from zeekagent.application.run_inputs import RunInputService
    from zeekagent.domain.runs import RunInputCreate

    runs, driver, *_ = execution
    questions = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    prior_calls = calls
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=run.generation,
            input={
                "content_blocks": [
                    {
                        "type": "text",
                        "text": "Finish with the recorded limitations: ACCEPT_WITH_LIMITATIONS",
                    }
                ]
            },
        ),
        run.version,
        "finish-verification",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)
    await driver.execute(await runs.claim("continued"))
    resumed = await runs.get(run.id)
    assert resumed.status == "succeeded"
    assert calls == prior_calls + 1
    assert any(
        "ACCEPT_WITH_LIMITATIONS" in str(message["content"])
        for message in execution[3][-1]["messages"]
        if message["role"] == "user"
    )
    assert next(phase for phase in resumed.phases if phase.phase == "verify").status == "failed"


async def test_automatic_repair_cannot_write_outside_the_original_change_set(execution, tmp_path):
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "review",
                "agent": "code-reviewer",
                "stage": "review",
                "instructions": "Review the modified file.",
            }
        ],
    )
    model_calls = 0
    reviews = 0
    repaired = False

    async def respond(payload):
        nonlocal model_calls, reviews, repaired
        model_calls += 1
        if model_calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "broken\n"})])
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "app.py"})])
            reviews += 1
            return json_stream(report("failed" if reviews == 1 else "passed"))
        if (
            "Repair the demonstrated defects" in json.dumps(payload["messages"][0]["content"])
            and not repaired
        ):
            repaired = True
            assert not {"run_shell", "delegate_task"}.intersection(
                item["function"]["name"] for item in payload.get("tools", [])
            )
            return tool_stream(
                [
                    ("write_file", {"path": "outside.py", "content": "forbidden\n"}),
                    (
                        "write_file",
                        {
                            "path": "app.py",
                            "content": "repaired\n",
                            "expected_digest": content_digest(b"broken\n"),
                        },
                    ),
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    copy, *_ = await services(execution, session)
    assert repaired, [
        (schema_name(payload), str(payload["messages"][0])[:200]) for payload in execution[3]
    ]
    assert (Path(copy.root_path) / "app.py").read_text() == "repaired\n"
    assert not (Path(copy.root_path) / "outside.py").exists()
    assert [(phase.iteration, phase.status) for phase in run.phases if phase.phase == "verify"] == [
        (0, "failed"),
        (1, "completed"),
    ]
    assert reviews == 2


async def test_verifier_shell_approval_resumes_once_and_uses_the_real_process_receipt(
    execution, tmp_path
):
    from tests.runtime.test_shell_tools import approve, python_command
    from zeekagent.application.agents import AgentService
    from zeekagent.application.approvals import ApprovalService
    from zeekagent.application.memories import MemoryService
    from zeekagent.application.run_continuations import RunContinuationService
    from zeekagent.domain.agents import AgentCreate

    runs, driver, *_ = execution
    prepare = runs.prepare_configuration

    async def legacy_configuration(session, request):
        return (await prepare(session, request)).model_copy(update={"file_tool_version": 35})

    runs.prepare_configuration = legacy_configuration
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "tests",
                "agent": "tester",
                "stage": "test",
                "requires_process": True,
                "instructions": "Run the relevant assertion and cite its process.",
            }
        ],
    )
    await MemoryService(runs.database, driver.connections.store).initialize()
    for name, role in [("build", "main"), ("tester", "sub")]:
        await AgentService(runs.database, driver.settings).create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": name,
                        "type": role,
                        "extends": "builtin",
                        "permission": "full",
                    },
                }
            ),
            "native-" + name,
        )
    calls = 0
    command = python_command(
        'from pathlib import Path; assert Path("app.py").read_text() == "value = 1\\n"; '
        'print("verified")'
    )

    async def respond(payload):
        nonlocal calls
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "value = 1\n"})])
        if schema_name(payload) == "VerificationReport":
            results = [
                json.loads(message["content"])
                for message in payload["messages"]
                if message["role"] == "tool"
            ]
            if not results:
                return tool_stream([("run_shell", {"command": command})])
            return json_stream({**report(), "process_ids": [results[-1]["process_id"]]})
        return chat_stream()

    transport(execution, respond)
    current = await start(execution, session)
    assert current.status == "waiting_approval"
    approvals = ApprovalService(runs.database)
    approvals.on_resolution = RunContinuationService(runs, driver.connections.saver).queue_approval
    pending = await approvals.list(
        run_id=current.id,
        job_id=None,
        status="pending",
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    assert len(pending.items) == 1
    await approve(approvals, pending.items[0])
    await driver.execute(await runs.claim("approved-verification"))
    final = await runs.get(current.id)
    assert final.status == "succeeded", final
    evidence = next(phase for phase in final.phases if phase.phase == "verify").details["reports"][
        "tests"
    ]
    assert evidence["report"]["status"] == "passed"
    assert len(evidence["receipts"]) == 1 and evidence["receipts"][0]["exit_code"] == 0
    processes = await driver.processes.list_run(
        final.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(processes.items) == 1
    assert processes.items[0]["invocation_id"] == evidence["invocation_id"]
    assert calls == 5
