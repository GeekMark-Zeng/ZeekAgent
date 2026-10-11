"""Advertised shell tools agree with the frozen and live execution ceilings."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_session_permissions import set_permission
from zeekagent.application.contexts import ContextService
from zeekagent.application.resources import ResourceService


@pytest.mark.parametrize("version", [37, 38])
async def test_workspace_shell_explains_per_command_scratch_lifetime_for_new_runs(
    execution, tmp_path, version
):
    runs, driver, _, requests, *_ = execution
    prepare = runs.prepare_configuration

    async def frozen_configuration(session, request):
        return (await prepare(session, request)).model_copy(update={"file_tool_version": version})

    runs.prepare_configuration = frozen_configuration
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")
    run = await accept(runs, session)
    await driver.execute(await runs.claim("scratch-capability"))
    assert (await runs.get(run.id)).status == "succeeded"
    instructions = json.dumps(requests[0]["messages"][0]["content"])
    assert ("new private TEMP" in instructions) is (version >= 38)
    assert "sandbox_permissions=require_escalated" in instructions
    assert "run_shell" in {tool["function"]["name"] for tool in requests[0]["tools"]}


async def test_legacy_host_shell_is_omitted_with_an_actionable_permission_diagnostic(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    prepare = runs.prepare_configuration

    async def legacy_configuration(session, request):
        return (await prepare(session, request)).model_copy(update={"file_tool_version": 35})

    runs.prepare_configuration = legacy_configuration
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")
    run = await accept(runs, session)
    await driver.execute(await runs.claim("native-capability"))
    assert (await runs.get(run.id)).status == "succeeded"
    names = {tool["function"]["name"] for tool in requests[0]["tools"]}
    assert "run_shell" not in names
    instructions = json.dumps(requests[0]["messages"][0]["content"])
    assert "session" in instructions and "workspace_full" in instructions
    context = await ContextService(runs.database).get(session_id=session)
    diagnostic = next(item for item in context.diagnostics if item.code == "shell_unavailable")
    assert diagnostic.details["reason"] == "shell_permission_ceiling"


async def test_readonly_delegation_does_not_advertise_a_shell(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if len(requests) == 1:
            return tool_stream(
                [
                    (
                        "delegate_task",
                        {
                            "agent": "tester",
                            "task": "Inspect test readiness",
                            "writable_paths": [],
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("delegated-capability"))
    assert (await runs.get(run.id)).status == "succeeded"
    child = next(
        payload
        for payload in requests
        if "Do not assume access to the parent conversation"
        in json.dumps(payload["messages"][0]["content"])
    )
    assert "run_shell" not in {tool["function"]["name"] for tool in child["tools"]}
    assert "whole-workspace write scope" in json.dumps(child["messages"][0]["content"])
