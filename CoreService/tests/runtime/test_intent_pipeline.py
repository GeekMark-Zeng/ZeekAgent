"""Native structured intent routes planning without publishing classifier JSON as dialogue."""

import json
from pathlib import Path

import pytest

from tests.integrations.test_models import chat_stream, event
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.application.history import HistoryService
from zeekagent.domain.runs import TurnCreate


def decision(intent="code_change", complexity="simple"):
    return {
        "intent": intent,
        "complexity": complexity,
        "estimated_files": 1,
        "needs_plan": intent == "plan" or complexity != "simple",
        "needs_verification": intent == "code_change",
        "suggested_sub_agents": [],
        "reason": "The explicit goal determines this route.",
    }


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
            return (
                json_stream(decision()) if native else tool_stream([("IntentDecision", decision())])
            )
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
    assert len(history.items) == 1
    assert history.items[0]["content_blocks"][0]["text"] == "Hello"
    assert len(requests) == 2
    if native:
        assert requests[0]["response_format"]["type"] == "json_schema"
    else:
        assert {tool["function"]["name"] for tool in requests[0]["tools"]} == {"IntentDecision"}


async def test_build_request_for_only_a_plan_cannot_write_implementation_files(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if len(requests) == 1:
            return json_stream(decision("plan"))
        if len(requests) == 2:
            return tool_stream(
                [
                    ("write_file", {"path": "implementation.txt", "content": "not permitted"}),
                    ("write_file", {"path": ".plan/task.md", "content": "The requested plan"}),
                ]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [
                    {"type": "text", "text": "Only produce a plan; do not implement it."}
                ]
            }
        ),
        "plan-only",
    )
    await driver.execute(await runs.claim("plan"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", requests
    copy, *_ = await services(execution, session)
    assert not (Path(copy.root_path) / "implementation.txt").exists()
    assert (Path(copy.root_path) / ".plan/task.md").read_text() == "The requested plan"
    assert next(phase for phase in run.phases if phase.phase == "execute").status == "skipped"
    assert len(requests) == 3


async def test_complex_authorized_change_plans_and_then_executes(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    prepare = runs.prepare_configuration

    async def legacy_configuration(session, request):
        return (await prepare(session, request)).model_copy(update={"file_tool_version": 35})

    runs.prepare_configuration = legacy_configuration

    async def respond(payload):
        if len(requests) == 1:
            return json_stream(decision(complexity="complex"))
        if len(requests) == 3:
            return tool_stream([("write_file", {"path": "implemented.txt", "content": "done"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [
                    {
                        "type": "text",
                        "text": "Complete this complex change, including implementation.",
                    }
                ]
            }
        ),
        "complex",
    )
    await driver.execute(await runs.claim("complex"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", requests
    copy, *_ = await services(execution, session)
    assert (Path(copy.root_path) / "implemented.txt").read_text() == "done"
    assert "only prepares an actionable plan" in json.dumps(requests[1]["messages"][0]["content"])
    assert "only prepares an actionable plan" not in json.dumps(
        requests[2]["messages"][0]["content"]
    )
    assert len(requests) == 4


async def test_build_implements_without_an_independent_planner_despite_classifier_suggestion(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    prepare = runs.prepare_configuration

    async def current_configuration(session, request):
        return (await prepare(session, request)).model_copy(update={"file_tool_version": 36})

    runs.prepare_configuration = current_configuration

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
    assert next(phase for phase in run.phases if phase.phase == "plan").status == "skipped"
    assert len(requests) == 3


async def test_continuing_an_existing_plan_does_not_repeat_planning(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if len(requests) == 1:
            return json_stream({**decision(complexity="moderate"), "needs_plan": False})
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
    assert next(phase for phase in run.phases if phase.phase == "plan").status == "skipped"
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
        return tool_stream([("IntentDecision", {"intent": "invented"})])

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement a change"}]}),
        "invalid",
    )
    await driver.execute(await runs.claim("invalid"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "failed"
    assert len(requests) == (0 if failure == "unsupported" else 1)
    intent = next(phase for phase in run.phases if phase.phase == "intent")
    assert intent.status == "failed" and intent.intent is None
    assert not any(phase.phase == "execute" for phase in run.phases)


async def test_plan_only_intent_does_not_allow_forced_writable_specialists(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        return json_stream(decision("plan"))

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [{"type": "text", "text": "Only plan the deployment"}],
                "mentioned_agents": ["devops"],
            }
        ),
        "bounded-plan",
    )
    await driver.execute(await runs.claim("bounded-plan"))
    assert (await runs.get(accepted.body["run_id"])).status == "failed"
    assert len(requests) == 1


async def test_intent_model_configuration_and_frozen_run_protect_provider(execution):
    import yaml

    from zeekagent.application.providers import ProviderService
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


async def test_disabling_pipeline_does_not_resolve_an_unused_intent_model(execution):
    runs, driver, session, requests, path, document = execution
    document["settings"]["pipeline"] = {"enabled": False, "intent_model_ref": "missing/model"}
    path.write_text(json.dumps(document))
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Hello"}]}),
        "disabled",
    )
    await driver.execute(await runs.claim("disabled"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert len(requests) == 1


async def test_planning_question_resumes_without_repeating_intent_analysis(execution, tmp_path):
    from zeekagent.application.run_collections import RunCollectionService
    from zeekagent.application.run_continuations import RunContinuationService
    from zeekagent.application.run_inputs import RunInputService
    from zeekagent.domain.runs import RunInputCreate

    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if len(requests) == 1:
            return json_stream(decision("plan"))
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
    assert len(requests) == 3
