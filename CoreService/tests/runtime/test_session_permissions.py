"""Session choices replace workspace defaults at the next dispatch boundary."""

import asyncio
import json
from pathlib import Path

import httpx2

from tests.integrations.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.application.resources import ResourceService
from zeekagent.domain.resources import SessionPatch
from zeekagent.integrations.models import ModelFactory


async def set_permission(resources, session_id, level):
    current = await resources.get_session(session_id)
    return await resources.update_session(
        session_id, SessionPatch(permission_level=level), current.version
    )


async def test_permission_changes_during_model_request_control_the_next_file_dispatch(
    execution, tmp_path
):
    runs, driver, _, _, _, _ = execution
    session_id = await workspace_session(execution, tmp_path / "project")
    resources = ResourceService(runs.database)
    await set_permission(resources, session_id, "workspace_readonly")
    run = await accept(runs, session_id)
    entered = [asyncio.Event(), asyncio.Event()]
    release = [asyncio.Event(), asyncio.Event()]
    count = 0

    async def respond(request):
        nonlocal count
        index = count
        count += 1
        if index < 2:
            entered[index].set()
            await release[index].wait()
            content = tool_stream(
                [("write_file", {"path": f"result-{index}.txt", "content": "saved"})]
            )
        else:
            content = chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    credentials = driver.factory_builder(driver.policy.authorize).credentials
    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(respond)
    )
    task = asyncio.create_task(driver.execute(await runs.claim("worker")))
    try:
        async with asyncio.timeout(15):
            await entered[0].wait()
            await set_permission(resources, session_id, "workspace_full")
            release[0].set()
            await entered[1].wait()
            await set_permission(resources, session_id, "workspace_readonly")
            release[1].set()
            await task
    finally:
        for event in release:
            event.set()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    from zeekagent.application.artifacts import ArtifactService
    from zeekagent.application.jobs import JobService
    from zeekagent.application.working_copies import WorkingCopyService

    copy = await WorkingCopyService(
        runs.database,
        driver.settings,
        JobService(runs.database),
        ArtifactService(runs.database, driver.settings),
    ).get((await resources.get_session(session_id)).working_copy_id)
    assert (Path(copy.root_path) / "result-0.txt").read_text() == "saved"
    assert not (Path(copy.root_path) / "result-1.txt").exists()
    assert (await runs.get(run.id)).status == "succeeded"


async def test_session_permission_is_independent_of_another_session_and_workspace_settings(
    execution, tmp_path
):
    runs, driver, other_id, _, config_path, document = execution
    session_id = await workspace_session(execution, tmp_path / "project")
    resources = ResourceService(runs.database)
    await set_permission(resources, session_id, "full")
    await set_permission(resources, other_id, "workspace_readonly")
    document["settings"]["permissions"] = {"max_level": "workspace_readonly"}
    config_path.write_text(json.dumps(document), encoding="utf-8")
    run = await accept(runs, session_id)
    configuration = await runs.configuration(run.id)
    assert configuration.tool_permissions["session"]["max_level"] == "full"
    assert (await resources.get_session(other_id)).permission_level == "workspace_readonly"


async def test_old_builtin_ancestor_default_does_not_block_a_session_permission_increase(execution):
    from zeekagent.runtime.agent_policy import AgentPolicy

    runs, driver, session_id, *_ = execution
    run = await accept(runs, session_id)
    configuration = await runs.configuration(run.id)
    binding = configuration.agent_binding
    legacy = binding.model_copy(
        update={
            "definition": binding.definition.model_copy(update={"permission": "workspace_full"})
        }
    )
    configuration.ancestor_agent_bindings = [legacy]
    limit = await AgentPolicy(runs.database, driver.settings, configuration).current_limit(
        "run_shell"
    )
    assert limit.permission == "full"


async def test_full_session_permission_allows_builtin_tester_shell_without_agent_overrides(
    execution, tmp_path
):
    from tests.runtime.test_delegation import transport
    from tests.runtime.test_file_mutations import services
    from tests.runtime.test_shell_tools import python_command

    runs, driver, _, requests, *_ = execution
    session_id = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session_id, "full")

    async def respond(payload):
        child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        if any(message["role"] == "tool" for message in payload["messages"]):
            return chat_stream()
        if child:
            assert "run_shell" in {tool["function"]["name"] for tool in payload["tools"]}
            return tool_stream(
                [
                    (
                        "run_shell",
                        {
                            "command": python_command(
                                'from pathlib import Path; Path("tested.txt").write_text("tested")'
                            )
                        },
                    )
                ]
            )
        return tool_stream(
            [
                (
                    "delegate_task",
                    {"agent": "tester", "task": "Run the test probe", "writable_paths": ["."]},
                )
            ]
        )

    transport(execution, respond)
    run = await accept(runs, session_id)
    await driver.execute(await runs.claim("full-session"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    copy, *_ = await services(execution, session_id)
    assert (Path(copy.root_path) / "tested.txt").read_text() == "tested"
    page = await driver.processes.list_run(run.id, limit=10, cursor=None, snapshot_cursor=None)
    assert len(page.items) == 1 and page.items[0]["exit_code"] == 0
