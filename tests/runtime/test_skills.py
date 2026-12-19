"""Exercise skill activation through the native model/tool loop and persisted history."""

import json
from pathlib import Path

import pytest

from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, messages
from zeekagent.adapters.engines.runtime.context.internal.application.context_clear import (
    ContextClearService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.skills import SkillService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.contexts import ContextClear
from zeekagent.domain.skills import SkillCreate, SkillPatch


async def create_skill(driver, name="example"):
    service = SkillService(driver.runs.database, driver.settings, driver.settings.user_home)
    result = await service.create(
        SkillCreate.model_validate(
            {
                "definition": {
                    "name": name,
                    "description": "Use for example requests.",
                    "body": "Unique skill instruction: verify the amber invariant.",
                },
                "write_scope": {"scope": "user"},
            }
        ),
        name,
    )
    return service, result.body


def system_text(request):
    return json.dumps([message for message in request["messages"] if message["role"] == "system"])


async def test_mistyped_resource_id_offers_short_name_without_activating_skill(execution):
    runs, driver, session, *_ = execution
    _, skill = await create_skill(driver, "check-release")
    bad_id = skill["id"][:-1] + ("0" if skill["id"][-1] != "0" else "1")
    requests = install_transport(execution, [("use_skill", {"name": bad_id})])
    await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    results = [m for m in await messages(runs, session) if m["role"] == "tool"]
    error = results[0]["content_blocks"][0]
    assert error["data"]["status"] == "error"
    assert "check-release" in error["text"]
    assert "amber invariant" not in system_text(requests[-1])


@pytest.mark.parametrize("tool_name", ["use_skill", "read_file"])
async def test_skill_body_loads_only_after_explicit_tool_and_survives_the_next_run(
    execution, tool_name
):
    runs, driver, session, _, _, _ = execution
    _, skill = await create_skill(driver)
    arguments = (
        {"name": "example"}
        if tool_name == "use_skill"
        else {"path": f"skill://{skill['id']}/SKILL.md"}
    )
    requests = install_transport(execution, [(tool_name, arguments)])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(requests) == 2
    assert "Use for example requests" in system_text(requests[0])
    assert "amber invariant" not in system_text(requests[0])
    assert "amber invariant" in system_text(requests[1])
    assert "zeek_skill_source" not in system_text(requests[1])
    context = await ContextService(runs.database).get(session_id=session)
    assert context.skill_names == ["example"]
    assert [(source.id, source.version) for source in context.skill_sources] == [
        (skill["id"], skill["version"])
    ]
    tools = [message for message in await messages(runs, session) if message["role"] == "tool"]
    assert len(tools) == 1 and tools[0]["content_blocks"][0]["data"]["status"] == "success"
    next_run = await accept(runs, session, "next")
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(next_run.id)).status == "succeeded"
    assert "amber invariant" in system_text(requests[-1])


async def test_disabling_a_skill_removes_future_injection_but_preserves_observed_context(execution):
    runs, driver, session, _, _, _ = execution
    service, skill = await create_skill(driver)
    requests = install_transport(execution, [("use_skill", {"name": "example"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    observed = await ContextService(runs.database).get(session_id=session)
    assert observed.skill_names == ["example"]
    await service.change(skill["id"], SkillPatch(enabled=False), skill["version"])
    assert (await ContextService(runs.database).get(session_id=session)).skill_names == ["example"]
    next_run = await accept(runs, session, "disabled")
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == (await runs.get(next_run.id)).status == "succeeded"
    assert "amber invariant" not in system_text(requests[-1])
    assert (await ContextService(runs.database).get(session_id=session)).skill_names == []


async def test_clear_does_not_inherit_loaded_skill_state_from_the_previous_run(execution):
    runs, driver, session, _, _, _ = execution
    await create_skill(driver)
    requests = install_transport(execution, [("use_skill", {"name": "example"})])
    await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    observed = await ContextService(runs.database).get(session_id=session)
    await ContextClearService(runs.database).clear(
        session, ContextClear(expected_context_version=observed.version), observed.version, "clear"
    )
    run = await accept(runs, session, "after-clear")
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert "amber invariant" not in system_text(requests[-1])
    assert (await ContextService(runs.database).get(session_id=session)).skill_names == []


async def test_skill_resource_read_is_bounded_and_does_not_activate_the_entry(execution):
    runs, driver, session, _, _, _ = execution
    _, skill = await create_skill(driver)
    directory = Path(skill["source"]["path"]).parent
    (directory / "guide.txt").write_text("First line\nSecond line\nThird line")
    requests = install_transport(
        execution,
        [
            (
                "read_file",
                {
                    "path": f"skill://{skill['id']}/guide.txt",
                    "max_lines": 1,
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    result = [message for message in requests[-1]["messages"] if message["role"] == "tool"][0]
    assert "First line" in result["content"] and "Second line" not in result["content"]
    assert "amber invariant" not in system_text(requests[-1])


async def test_readonly_helper_can_read_a_skill_asset_without_a_workspace(execution):
    from tests.runtime.test_delegation import transport
    from tests.runtime.test_file_tools import tool_stream

    runs, driver, session, requests, *_ = execution
    _, skill = await create_skill(driver)
    (Path(skill["source"]["path"]).parent / "guide.txt").write_text("HELPER_ASSET")
    observed = []

    async def respond(payload):
        tool_results = [item for item in payload["messages"] if item["role"] == "tool"]
        if "Do not assume access to the parent conversation" in system_text(payload):
            if not tool_results:
                return tool_stream([("read_file", {"path": f"skill://{skill['id']}/guide.txt"})])
            observed.extend(item["content"] for item in tool_results)
        elif not tool_results:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Read the example skill guide.",
                            "title": "code-reviewer",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("helper-skill"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(observed) == 1 and "HELPER_ASSET" in observed[0]
