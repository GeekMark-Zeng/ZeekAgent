"""Native structured intent precedes execution without classifier JSON in dialogue."""

import json
from pathlib import Path

import pytest

from tests.integration.test_models import chat_stream, event
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.runs import TurnCreate


def decision(intent="code_change", complexity="simple"):
    return {
        "intent": intent,
        "complexity": complexity,
        "estimated_files": 1,
        "needs_verification": intent == "code_change",
        "acceptance_outcomes": [
            {
                "requirement": "Deliver the requested workspace change.",
                "kind": "behavior",
                "viewports": [],
                "persistent": False,
            }
        ]
        if intent == "code_change"
        else [],
        "reason": "The explicit goal determines this route.",
        "task_constraint": {
            "action": "keep",
            "evidence": "",
            "write_scope": None,
            "release_ids": [],
            "question": "",
        },
    }


def document_decision():
    value = decision()
    value["acceptance_outcomes"][0].update(
        requirement="Review the requested document.", kind="documentation"
    )
    return value


def json_stream(value):
    base = {
        "id": "intent-response",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "test-model",
    }
    return (
        event(
            {
                **base,
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": json.dumps(value)},
                        "finish_reason": None,
                    }
                ],
            }
        )
        + event({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        + "data: [DONE]\n\n"
    )


def with_steering(payload, value):
    """Supply the steering fields only when this fixture receives that response contract."""
    if '"steering"' not in json.dumps(payload).replace("\\", ""):
        return value
    return {
        **value,
        "steering": {
            "reply": "I will preserve the existing work and follow the updated constraints.",
            "change": "response_only",
            "objective": "Complete the original task within the current user constraints.",
            "acceptance_criteria": ["Complete the original requirements within the current scope"],
            "superseded_decisions": [],
            "affected_task_ids": [],
        },
    }


@pytest.mark.parametrize("native", [True, False])
async def test_schema_validated_intent_precedes_execution_without_a_classifier_message(
    execution, tmp_path, native
):
    runs, driver, _, requests, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    document["settings"]["pipeline"] = {"intent": "always"}
    document["providers"]["test"]["definition"]["model_profiles"][0]["structured_output"] = native
    path.write_text(json.dumps(document))

    async def respond(payload):
        if len(requests) == 1:
            return json_stream(decision())
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Implement the requested change."}]}
        ),
        "classified",
    )
    await driver.execute(await runs.claim("intent"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", requests
    intent = next(phase for phase in run.phases if phase.phase == "intent")
    assert intent.status == "completed" and intent.intent.intent == "code_change"
    assert len(intent.details["public_outputs"]) == 1
    history = await HistoryService(runs.database).list_messages(
        session, role="assistant", invocation_id=None, limit=50, cursor=None, snapshot_cursor=None
    )
    blocks = [block for message in history.items for block in message["content_blocks"]]
    assert len(blocks) == 1
    assert blocks[0]["text"] == "Hello"
    assert len(requests) == 2
    if native:
        assert requests[0]["response_format"]["type"] == "json_schema"
    else:
        assert not requests[0].get("tools")
        assert not requests[0].get("response_format")
        assert '"title":"IntentDecision"' in json.dumps(requests[0]["messages"]).replace("\\", "")


async def test_complex_build_implements_without_an_independent_planner(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if len(requests) == 1:
            return json_stream(decision(complexity="complex"))
        if len(requests) == 2:
            return tool_stream([("write_file", {"path": "implemented.txt", "content": "done"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement this game."}]}),
        "direct-build",
    )
    await driver.execute(await runs.claim("direct-build"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", requests
    copy, *_ = await services(execution, session)
    assert (Path(copy.root_path) / "implemented.txt").read_text() == "done"
    assert not any(phase.phase == "plan" for phase in run.phases)
    assert len(requests) == 3


async def test_continuing_an_existing_plan_does_not_repeat_planning(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if len(requests) == 1:
            return json_stream(decision(complexity="moderate"))
        if len(requests) == 2:
            return tool_stream([("write_file", {"path": "main.py", "content": "print('ready')"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Continue the agreed plan."}]}
        ),
        "continue-plan",
    )
    await driver.execute(await runs.claim("continue-plan"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded"
    assert not any(phase.phase == "plan" for phase in run.phases)
    copy, *_ = await services(execution, session)
    assert (Path(copy.root_path) / "main.py").read_text() == "print('ready')"
    assert len(requests) == 3


@pytest.mark.parametrize("failure", ["unsupported", "invalid_schema"])
async def test_required_intent_failure_prevents_execution(execution, tmp_path, failure):
    runs, driver, _, requests, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(structured_output=False, tool_calling=failure != "unsupported")
    document["settings"]["pipeline"] = {"intent": "always"}
    path.write_text(json.dumps(document))

    async def respond(payload):
        # The fallback requested JSON data, so exercise all schema-correction attempts.
        assert not payload.get("tools")
        return json_stream({"intent": "invented"})

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement a change"}]}),
        "invalid",
    )
    await driver.execute(await runs.claim("invalid"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "failed"
    assert len(requests) == 3
    intent = next(phase for phase in run.phases if phase.phase == "intent")
    assert intent.status == "failed" and intent.intent is None
    assert not any(phase.phase == "execute" for phase in run.phases)


async def test_undeclared_intent_tool_call_stops_without_format_retry_or_execution(
    execution, tmp_path
):
    runs, driver, _, requests, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(structured_output=False, tool_calling=False)
    document["settings"]["pipeline"] = {"intent": "always"}
    path.write_text(json.dumps(document))

    async def respond(payload):
        assert not payload.get("tools")
        return tool_stream([("IntentDecision", {"intent": "invented"})])

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement a change"}]}),
        "undeclared-intent-tool",
    )
    await driver.execute(await runs.claim("undeclared-intent-tool"))
    run = await runs.get(accepted.body["run_id"])
    assert len(requests) == 1 and run.status == "failed"
    assert "no tool was executed" in run.reason
    assert not any(phase.phase == "execute" for phase in run.phases)


async def test_zeekagent_rejects_unavailable_writer_before_intent(execution, tmp_path):
    from zeekagent.domain.errors import ErrorCode, ServiceError

    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    with pytest.raises(ServiceError) as error:
        await runs.create_turn(
            session,
            TurnCreate(
                input={
                    "content_blocks": [{"type": "text", "text": "Only plan the deployment"}],
                    "mentioned_agents": ["devops"],
                }
            ),
            "bounded-plan",
        )
    assert error.value.code == ErrorCode.PERMISSION_DENIED
    assert requests == []


async def test_intent_model_configuration_and_frozen_run_protect_provider(execution):
    import yaml

    from zeekagent.adapters.engines.runtime.execution.internal.application.providers import (
        ProviderService,
    )
    from zeekagent.domain.errors import ServiceError
    from zeekagent.domain.providers import ProviderCreate

    runs, driver, session, _, path, document = execution
    providers = ProviderService(runs.database, driver.settings, driver.credentials)
    provider = (
        await providers.create(
            ProviderCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "enabled": True,
                    "definition": {**document["providers"]["test"]["definition"], "name": "intent"},
                }
            ),
            "intent-provider",
        )
    ).body
    current = yaml.safe_load(path.read_text(encoding="utf-8"))
    current["settings"]["pipeline"] = {"intent_model_ref": "intent/test-model"}
    path.write_text(json.dumps(current))
    with pytest.raises(ServiceError) as error:
        await providers.delete(provider["id"], provider["version"])
    assert "configuration:pipeline:user" in error.value.details["dependencies"]
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Hello"}]}),
        "frozen-intent",
    )
    current["settings"]["pipeline"]["intent_model_ref"] = None
    path.write_text(json.dumps(current))
    with pytest.raises(ServiceError) as error:
        await providers.delete(provider["id"], provider["version"])
    assert "run:" + accepted.body["run_id"] in error.value.details["dependencies"]


async def test_disabling_pipeline_still_validates_the_scope_model(execution):
    from zeekagent.domain.errors import ServiceError

    runs, driver, session, requests, path, document = execution
    document["settings"]["pipeline"] = {"enabled": False, "intent_model_ref": "missing/model"}
    path.write_text(json.dumps(document))
    with pytest.raises(ServiceError, match="The selected provider is not configured"):
        await runs.create_turn(
            session,
            TurnCreate(input={"content_blocks": [{"type": "text", "text": "Hello"}]}),
            "disabled",
        )
    assert requests == []


async def test_discussion_answer_checks_new_scope_without_repeating_work(execution, tmp_path):
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
        RunCollectionService,
    )
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
        RunContinuationService,
    )
    from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
        RunInputService,
    )
    from zeekagent.domain.runs import RunInputCreate

    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", payload.get("tools"))):
            return json_stream(decision("question"))
        if len(requests) == 2:
            return tool_stream([("ask_user", {"prompt": "Which component?"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Only produce a plan."}]}),
        "planning-question",
    )
    identifier = accepted.body["run_id"]
    await driver.execute(await runs.claim("first"))
    current = await runs.get(identifier)
    assert current.status == "waiting_input", requests
    questions = await RunCollectionService(runs.database).page(
        identifier, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    await RunInputService(runs.database).submit(
        identifier,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": "Storage"}]},
        ),
        current.version,
        "answer",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(identifier)
    await driver.execute(await runs.claim("second"))
    assert (await runs.get(identifier)).status == "succeeded", requests
    assert len(requests) == 4
