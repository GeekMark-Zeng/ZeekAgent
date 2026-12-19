"""Advertised shell tools agree with the frozen and live execution ceilings."""

import json

from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_session_permissions import set_permission
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)


async def test_workspace_shell_explains_per_command_scratch_lifetime_for_new_runs(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")
    run = await accept(runs, session)
    await driver.execute(await runs.claim("scratch-capability"))
    assert (await runs.get(run.id)).status == "succeeded"
    instructions = json.dumps(requests[0]["messages"][0]["content"])
    assert "new private TEMP" in instructions
    assert "sandbox_permissions=require_escalated" in instructions
    assert "run_shell" in {tool["function"]["name"] for tool in requests[0]["tools"]}


async def test_readonly_delegation_does_not_advertise_a_shell(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if len(requests) == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect test readiness",
                            "title": "tester",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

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
    assert "Analysis and verification tasks cannot change source files" in json.dumps(
        child["messages"][0]["content"]
    )
