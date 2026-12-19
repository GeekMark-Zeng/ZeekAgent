"""Session choices replace workspace defaults at the next dispatch boundary."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.domain.resources import SessionPatch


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
    from zeekagent.adapters.engines.langgraph.execution.internal.application import workspace_files
    from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
    from zeekagent.adapters.storage.internal.application.jobs import JobService

    copy = await workspace_files.WorkspaceFileService(
        runs.database,
        driver.settings,
        JobService(runs.database),
        ArtifactService(runs.database, driver.settings),
    ).get((await resources.get_session(session_id)).working_copy_id)
    assert (Path(copy.root_path) / "result-0.txt").read_text() == "saved"
    assert not (Path(copy.root_path) / "result-1.txt").exists()
    assert (await runs.get(run.id)).status == "succeeded"


async def test_session_permission_is_independent_of_another_session(execution, tmp_path):
    runs, driver, other_id, _, config_path, document = execution
    session_id = await workspace_session(execution, tmp_path / "project")
    resources = ResourceService(runs.database)
    await set_permission(resources, session_id, "full")
    await set_permission(resources, other_id, "workspace_readonly")
    run = await accept(runs, session_id)
    configuration = await runs.configuration(run.id)
    assert configuration.tool_permissions["session"]["max_level"] == "full"
    assert (await resources.get_session(other_id)).permission_level == "workspace_readonly"


@pytest.mark.parametrize(
    ("level", "has_workspace", "can_write"),
    [("workspace_full", True, True), ("workspace_full", False, False), ("full", False, True)],
)
async def test_model_receives_session_choice_and_matching_workspace_write_tools(
    execution, tmp_path, level, has_workspace, can_write
):
    runs, driver, session_id, requests, _, _ = execution
    if has_workspace:
        session_id = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session_id, level)
    run = await accept(runs, session_id)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(requests) == 1
    system = next(message for message in requests[0]["messages"] if message["role"] == "system")
    assert f"Current session permissions: {level}." in json.dumps(system["content"])
    names = {tool["function"]["name"] for tool in requests[0]["tools"]}
    assert ("write_file" in names) is can_write


async def test_late_workspace_permission_cannot_activate_an_unadvertised_external_write(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    resources = ResourceService(runs.database)
    await set_permission(resources, session, "workspace_readonly")
    run = await accept(runs, session)
    outside = tmp_path / "other.txt"
    requests = []

    async def respond(request):
        parameters = json.loads(request.content)
        requests.append(parameters)
        if len(requests) == 1:
            assert "write_file" not in {tool["function"]["name"] for tool in parameters["tools"]}
            await set_permission(resources, session, "full")
            content = tool_stream([("write_file", {"path": str(outside), "content": "unexpected"})])
        else:
            content = chat_stream()
        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, text=content)

    credentials = driver.factory_builder(driver.policy.authorize).credentials
    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(respond)
    )
    await driver.execute(await runs.claim("external-change"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert not outside.exists()
    feedback = next(item for item in requests[1]["messages"] if item["role"] == "tool")
    assert json.loads(feedback["content"])["executed"] is False
