"""Verify real pipeline delegation, file scopes, and decisions through the public run services."""

import json
from pathlib import Path

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_skills import system_text
from tests.runtime.test_verification_graph import report
from zeekagent.domain.runs import TurnCreate
from zeekagent.persistence.blobs import content_digest


def schema_name(payload):
    for message in reversed(payload.get("messages", [])):
        content = message.get("content")
        if isinstance(content, str) and content.startswith(
            "Use the available tools only when needed."
        ):
            return json.loads(content.partition("\n")[2]).get("title")
    return payload.get("response_format", {}).get("json_schema", {}).get("name") or next(
        (
            item["function"]["name"]
            for item in payload.get("tools", [])
            if item["function"]["name"] in {"VerificationReport", "IntentDecision"}
        ),
        None,
    )


async def configure(execution, tmp_path, *, checks=None, max_repairs=None, mode="deepbuild"):
    _, _, _, _, path, document = execution
    session = await workspace_session(execution, tmp_path / "project", mode=mode)
    document["settings"]["pipeline"] = {
        "intent": "off",
        "verification": {
            "enabled": True,
            "checks": checks
            if checks is not None
            else [
                {
                    "name": "tests",
                    "stage": "test",
                    "requires_process": True,
                    "paths": ["*.py", "**/*.py"],
                    "instructions": "Run the affected assertions and cite process evidence.",
                },
                {
                    "name": "review",
                    "stage": "review",
                    "instructions": "Inspect the changed source and cite dependency paths.",
                },
            ],
            **({"max_repairs": max_repairs} if max_repairs is not None else {}),
        },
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

    async def respond(payload):
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    prompt = system_text(
        next(payload for payload in execution[3] if schema_name(payload) != "IntentDecision")
    )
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
        if schema_name(payload) == "IntentDecision":
            return (
                json_stream(decision()) if native else tool_stream([("IntentDecision", decision())])
            )
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Updated guide."})])
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            value = report(dependencies=["guide.md"])
            return json_stream(value)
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
        names = {
            block["tool_name"]
            for message in records.items
            for block in message["content_blocks"]
        }
        assert "read_file" in names
        assert "VerificationReport" not in names


async def test_model_claim_of_passing_tests_without_a_process_receipt_waits_for_a_decision(
    execution, tmp_path
):
    session = await configure(execution, tmp_path, max_repairs=0)
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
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
    from zeekagent.persistence.development_repository import get_development

    async with runs.database.engine.connect() as connection:
        development = await get_development(connection, resumed.development_id)
    assert development.status == "paused"


async def test_automatic_repair_cannot_write_outside_the_original_change_set(execution, tmp_path):
    from zeekagent.application.agents import AgentService
    from zeekagent.builtin.agents import definitions
    from zeekagent.domain.agents import AgentCreate

    runs, driver, *_ = execution
    definition = definitions()["deepbuild"].model_copy(
        update={"name": "bounded-repair", "collaboration_mode": "none"}
    )
    await AgentService(runs.database, driver.settings).create(
        AgentCreate(definition=definition, write_scope={"scope": "user"}), "bounded-repair"
    )
    session = await configure(
        execution,
        tmp_path,
        mode="user:bounded-repair",
        checks=[{"name": "review", "stage": "review", "instructions": "Review the modified file."}],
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


async def test_verifier_validation_uses_the_real_process_receipt(execution, tmp_path):
    from tests.runtime.test_shell_tools import python_command
    from zeekagent.application.memories import MemoryService

    runs, driver, *_ = execution
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "tests",
                "stage": "test",
                "requires_process": True,
                "instructions": "Run the relevant assertion and cite its process.",
            }
        ],
    )
    await MemoryService(runs.database, driver.connections.store).initialize()
    calls = 0
    command = python_command(
        'from pathlib import Path; assert Path("app.py").read_text() == "value = 1\\n"; '
        'print("verified")'
    )

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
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
                return tool_stream([("run_validation", {"command": command})])
            if "process_id" not in results[-1]:
                return json_stream(
                    {
                        **report("blocked"),
                        "summary": results[-1].get("message", "No process receipt."),
                    }
                )
            return json_stream({**report(), "process_ids": [results[-1]["process_id"]]})
        return chat_stream()

    transport(execution, respond)
    final = await start(execution, session)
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
