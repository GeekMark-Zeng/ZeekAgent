"""User-selected skills load before the first model decision without a fabricated tool call."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_delegation import question_parent, transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages, tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering
from tests.runtime.test_skills import create_skill, system_text
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.engines.runtime.context.internal.application.context_clear import (
    ContextClearService,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.contexts import ContextClear
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import RunInputCreate, TurnCreate
from zeekagent.domain.skills import SkillPatch


def selected_input(identifier):
    return {
        "content_blocks": [{"type": "text", "text": "Review this task."}],
        "selected_skill_ids": [identifier],
    }


async def test_selected_skill_is_in_the_first_model_input_and_recorded_context(execution):
    runs, driver, session, requests, *_ = execution
    _, skill = await create_skill(driver)
    accepted = await runs.create_turn(
        session, TurnCreate(input=selected_input(skill["id"])), "selected"
    )
    await driver.execute(await runs.claim("selected-worker"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert len(requests) == 1
    assert "amber invariant" in system_text(requests[0])
    context = await ContextService(runs.database).get(session_id=session)
    assert context.skill_names == ["example"]
    assert [(item.id, item.version) for item in context.skill_sources] == [
        (skill["id"], skill["version"])
    ]
    history = await messages(runs, session)
    user = next(item for item in history if item["role"] == "user")
    assert user["content_blocks"][0]["text"] == "Review this task."
    assert user["content_blocks"][0]["data"]["selected_skill_ids"] == [skill["id"]]
    assert not any(item["role"] == "tool" for item in history)


@pytest.mark.parametrize("missing", [False, True])
async def test_unavailable_selected_skill_is_rejected_at_admission(execution, missing):
    runs, driver, session, requests, *_ = execution
    service, skill = await create_skill(driver)
    await service.change(skill["id"], SkillPatch(enabled=False), skill["version"])
    with pytest.raises(ServiceError) as failure:
        await runs.create_turn(
            session,
            TurnCreate(input=selected_input("missing" if missing else skill["id"])),
            "rejected",
        )
    assert failure.value.status_code in {403, 404}
    assert not requests


async def test_revoked_selected_skill_fails_before_model_execution(execution):
    runs, driver, session, requests, *_ = execution
    service, skill = await create_skill(driver)
    accepted = await runs.create_turn(
        session, TurnCreate(input=selected_input(skill["id"])), "selected"
    )
    await service.change(skill["id"], SkillPatch(enabled=False), skill["version"])
    await driver.execute(await runs.claim("revoked-worker"))
    assert (await runs.get(accepted.body["run_id"])).status == "failed"
    assert not requests


async def test_selected_skill_does_not_override_agent_skill_scope(execution):
    runs, driver, session, requests, *_ = execution
    _, skill = await create_skill(driver)
    await question_parent(execution)
    with pytest.raises(ServiceError) as failure:
        await runs.create_turn(
            session,
            TurnCreate(input=selected_input(skill["id"])),
            "limited-agent",
        )
    assert failure.value.status_code == 403
    assert not requests


async def test_selected_skill_loads_at_the_steering_boundary(execution):
    runs, driver, session, requests, *_ = execution
    _, skill = await create_skill(driver)
    owner = {}
    main_requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(with_steering(payload, decision("question")))
        main_requests.append(payload)
        if len(main_requests) == 1:
            current = await runs.get(owner["run_id"])
            await RunInputService(runs.database).submit(
                current.id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=current.generation,
                    input=selected_input(skill["id"]),
                ),
                current.version,
                "select-skill",
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Original task"}]}),
        "original",
    )
    owner["run_id"] = accepted.body["run_id"]
    await driver.execute(await runs.claim("steer-worker"))
    final = await runs.get(owner["run_id"])
    assert final.status == "succeeded" and final.generation == 1
    assert len(main_requests) == 2
    assert "amber invariant" not in system_text(main_requests[0])
    assert "amber invariant" in system_text(main_requests[1])


async def test_selected_skill_is_scoped_to_main_agent_not_delegated_reports(execution):
    runs, driver, session, requests, *_ = execution
    _, skill = await create_skill(driver)
    child_requests = []
    main_requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(with_steering(payload, decision("question")))
        if "Do not assume access to the parent conversation" in system_text(payload):
            child_requests.append(payload)
            return chat_stream()
        main_requests.append(payload)
        if len(main_requests) == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Focused analysis",
                            "purpose": "analysis",
                            "task": "Inspect the task without inheriting selected parent skills.",
                            "acceptance_criteria": ["Return supported findings."],
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input=selected_input(skill["id"])),
        "with-specialist",
    )
    await driver.execute(await runs.claim("specialist-worker"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert child_requests
    assert all("amber invariant" not in system_text(item) for item in child_requests)
    assert "amber invariant" in system_text(main_requests[0])


async def test_selected_skill_is_rebuilt_from_history_until_context_is_cleared(execution):
    runs, driver, session, requests, *_ = execution
    _, skill = await create_skill(driver)
    await runs.create_turn(session, TurnCreate(input=selected_input(skill["id"])), "selected")
    await driver.execute(await runs.claim("first"))
    followup = await accept(runs, session, "followup")
    await driver.execute(await runs.claim("followup"))
    assert (await runs.get(followup.id)).status == "succeeded"
    assert "amber invariant" in system_text(requests[-1])
    observed = await ContextService(runs.database).get(session_id=session)
    await ContextClearService(runs.database).clear(
        session, ContextClear(expected_context_version=observed.version), observed.version, "clear"
    )
    fresh = await accept(runs, session, "after-clear")
    await driver.execute(await runs.claim("fresh"))
    assert (await runs.get(fresh.id)).status == "succeeded"
    assert "amber invariant" not in system_text(requests[-1])
