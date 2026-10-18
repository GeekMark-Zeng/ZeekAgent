"""Frozen custom main-agent definitions drive native model selection, prompts, and tool ceilings."""

import json
from pathlib import Path

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.application.agents import AgentService
from zeekagent.application.approvals import ApprovalService
from zeekagent.application.contexts import ContextService
from zeekagent.application.resources import ResourceService
from zeekagent.domain.agents import AgentCreate, AgentPatch
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import SessionCreate, SessionPatch


async def custom_session(execution, *, permission="workspace_readonly", tools=None, model_ref=None):
    runs, driver, *_ = execution
    agents = AgentService(runs.database, driver.settings)
    created = await agents.create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "custom",
                    "type": "main",
                    "description": "Custom",
                    "system_prompt": "FROZEN_CUSTOM_PROMPT",
                    "permission": permission,
                    "tools": tools or [],
                    "model_ref": model_ref,
                },
            }
        ),
        "custom",
    )
    resources = ResourceService(runs.database, verify_agent=agents.validate_main)
    session = await resources.create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local", mode="custom"),
        "custom-session",
    )
    return agents, created.body, session.body["id"], resources


async def test_agent_model_and_prompt_are_frozen_until_the_next_turn(execution):
    runs, driver, _, requests, path, document = execution
    profile = {
        **document["providers"]["test"]["definition"]["model_profiles"][0],
        "name": "agent-model",
    }
    document["providers"]["test"]["definition"]["model_profiles"].append(profile)
    path.write_text(json.dumps(document))
    agents, agent, session, _ = await custom_session(execution, model_ref="test/agent-model")
    run = await accept(runs, session)
    frozen = await runs.configuration(run.id)
    assert frozen.agent_binding.id == agent["id"]
    assert frozen.model_binding.selection_source == "agent"
    changed = await agents.change(
        agent["id"],
        AgentPatch(
            definition={
                **agent["definition"],
                "system_prompt": "NEXT_CUSTOM_PROMPT",
                "model_ref": None,
            }
        ),
        agent["version"],
    )
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert requests[0]["model"] == "agent-model"
    assert "FROZEN_CUSTOM_PROMPT" in json.dumps(requests[0]["messages"][0]["content"])
    assert "NEXT_CUSTOM_PROMPT" not in json.dumps(requests[0]["messages"][0]["content"])
    context = await ContextService(runs.database).get(session_id=session)
    assert [(item.id, item.version) for item in context.agent_sources] == [
        (agent["id"], agent["version"])
    ]
    second = await accept(runs, session, "second")
    await driver.execute(await runs.claim("second"))
    assert (await runs.get(second.id)).status == "succeeded"
    assert requests[-1]["model"] == "test-model"
    assert "NEXT_CUSTOM_PROMPT" in json.dumps(requests[-1]["messages"][0]["content"])
    assert (await runs.configuration(second.id)).agent_binding.version == changed.body["version"]


async def test_disabling_selected_agent_prevents_a_queued_model_request(execution):
    runs, driver, _, requests, *_ = execution
    agents, agent, session, _ = await custom_session(execution)
    run = await accept(runs, session)
    await agents.change(agent["id"], AgentPatch(enabled=False), agent["version"])
    await driver.execute(await runs.claim("disabled"))
    assert not requests
    assert (await runs.get(run.id)).status == "failed"


async def test_custom_main_agent_cannot_be_replaced_with_a_subagent_mode(execution):
    agents, _, _, resources = await custom_session(execution)
    await agents.create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "analysis-template",
                    "type": "sub",
                    "description": "A read-only task template",
                    "system_prompt": "Inspect the assigned input.",
                    "permission": "workspace_readonly",
                    "tools": ["read_file"],
                },
            }
        ),
        "analysis-template",
    )
    with pytest.raises(ServiceError) as caught:
        await resources.create_session(
            SessionCreate(
                workspace_id=None, execution_mode="trusted_local", mode="user:analysis-template"
            ),
            "invalid-mode",
        )
    assert caught.value.status_code == 422


@pytest.mark.parametrize("change", ["permission", "tools"])
async def test_live_agent_reductions_stop_file_writes_even_with_frozen_full_permission(
    execution, tmp_path, change
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    agents = AgentService(runs.database, driver.settings)
    agent = (
        await agents.create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": "custom",
                        "type": "main",
                        "description": "Custom",
                        "system_prompt": "Modify the file.",
                        "permission": "workspace_full",
                        "tools": ["write_file", "read_file"],
                    },
                }
            ),
            "custom",
        )
    ).body
    resources = ResourceService(runs.database, verify_agent=agents.validate_main)
    current = await resources.get_session(session)
    await resources.update_session(session, SessionPatch(mode="custom"), current.version)
    requests = install_transport(
        execution, [("write_file", {"path": "blocked.txt", "content": "not allowed"})]
    )
    run = await accept(runs, session)
    definition = {
        **agent["definition"],
        **(
            {"permission": "workspace_readonly"}
            if change == "permission"
            else {"tools": ["read_file"]}
        ),
    }
    await agents.change(agent["id"], AgentPatch(definition=definition), agent["version"])
    await driver.execute(await runs.claim("reduced"))
    assert (await runs.get(run.id)).status == "succeeded"
    copy, *_ = await services(execution, session)
    assert not (Path(copy.root_path) / "blocked.txt").exists()
    tool = next(message for message in requests[-1]["messages"] if message["role"] == "tool")
    assert "prohibited" in tool["content"] or "does not allow" in tool["content"]
    assert not [row for row in await effect_rows(runs, run.id) if row["status"] == "succeeded"]
    if change == "tools":
        assert "write_file" not in {item["function"]["name"] for item in requests[0]["tools"]}


async def test_custom_workspace_agent_cannot_escalate_past_its_hard_host_ceiling(
    execution, tmp_path
):
    runs, driver, *_ = execution
    _, _, _, resources = await custom_session(
        execution, permission="workspace_full", tools=["run_shell"]
    )
    session = await workspace_session(execution, tmp_path / "project")
    current = await resources.get_session(session)
    await resources.update_session(session, SessionPatch(mode="custom"), current.version)
    requests = install_transport(
        execution,
        [
            (
                "run_shell",
                {
                    "command": "echo forbidden",
                    "sandbox_permissions": "require_escalated",
                    "justification": "Request host execution beyond this custom agent's ceiling.",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("native-ceiling"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert await effect_rows(runs, run.id) == []
    assert not driver.processes.active
    approvals = await ApprovalService(runs.database).list(
        run_id=run.id, job_id=None, status=None, limit=10, cursor=None, snapshot_cursor=None
    )
    assert approvals.items == []
    tool = next(message for message in requests[-1]["messages"] if message["role"] == "tool")
    assert "hard permission ceiling" in tool["content"] and "agent" in tool["content"]


async def test_session_and_active_run_references_protect_the_selected_agent(execution):
    runs, driver, *_ = execution
    agents, agent, session, resources = await custom_session(execution)
    run = await accept(runs, session)
    with pytest.raises(ServiceError) as error:
        await agents.change(agent["id"], None, agent["version"])
    assert {session, run.id} <= set(error.value.details["referenced_by"])
    current = await resources.get_session(session)
    await resources.update_session(session, SessionPatch(mode="deepbuild"), current.version)
    with pytest.raises(ServiceError) as error:
        await agents.change(agent["id"], None, agent["version"])
    assert error.value.details["referenced_by"] == [run.id]
    await driver.execute(await runs.claim("finish-original"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert (await agents.change(agent["id"], None, agent["version"])).status_code == 204
