"""Collaboration policies remain explicit and preserve legacy serialized identities."""

import pytest
from pydantic import ValidationError

from zeekagent.domain.agents import AgentDefinition
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import RunConfiguration
from zeekagent.modules.execution.internal.runtime.collaboration_policy import (
    check_collaboration_tool,
)


def configuration(**changes):
    return RunConfiguration(
        **{
            "model_ref": None,
            "execution_mode": "trusted_local",
            "workspace_id": None,
            "context_epoch": 0,
            "limits": {},
            **changes,
        }
    )


def definition(**changes):
    return AgentDefinition(
        **{
            "name": "custom",
            "type": "main",
            "description": "Custom implementation",
            "system_prompt": "Complete the task.",
            **changes,
        }
    )


@pytest.mark.parametrize(
    "tool",
    [
        "start_agent_task",
        "reply_agent_task",
        "cancel_agent_task",
        "wait_agent_tasks",
        "get_agent_tasks",
        "configure_module_pipeline",
        "accept_module_delivery",
        "repair_module_deliveries",
    ],
)
def test_subagent_cannot_register_coordinator_tools(tool):
    with pytest.raises(ValidationError, match="cannot delegate"):
        definition(type="sub", tools=[tool])


def test_blocked_reporting_does_not_grant_child_delegation_authority():
    value = definition(type="sub", tools=["read_file", "report_agent_blocked"])
    assert value.tools == ["read_file", "report_agent_blocked"]


def test_child_can_declare_delivery_reporting_without_coordinator_authority():
    value = definition(type="sub", tools=["read_file", "publish_module_delivery"])
    assert value.tools == ["read_file", "publish_module_delivery"]
    assert value.delegation.enabled is False


def test_main_agent_inheritance_preserves_omitted_strategy():
    inherited = AgentDefinition(name="zeekagent", type="main", extends="builtin")
    assert "collaboration_mode" not in inherited.model_dump(mode="json")


@pytest.mark.parametrize("tool", ["write_file", "run_shell", "run_workflow", "mcp_write"])
def test_zeekagent_child_cannot_bypass_readonly_assignment(tool):
    value = configuration(
        task_scope_required=True,
        delegation_task_id="helper",
    )
    with pytest.raises(ServiceError) as error:
        check_collaboration_tool(value, tool)
    assert error.value.status_code == 403
    assert error.value.details["reason"] in {
        "collaboration_tool_scope",
        "collaboration_workflow_boundary",
    }


def test_zeekagent_developer_requires_active_execution_identity_and_exact_scope():
    value = configuration(
        task_scope_required=True,
        delegation_task_id="developer",
    )
    with pytest.raises(ServiceError):
        check_collaboration_tool(value, "edit_file")
    active = value.model_copy(update={"delegation_epoch": 2, "delegated_write_paths": ["app.py"]})
    check_collaboration_tool(active, "edit_file")
    with pytest.raises(ServiceError):
        check_collaboration_tool(active, "run_shell")


def test_readonly_helper_can_request_isolated_validation():
    value = configuration(
        task_scope_required=True,
        delegation_task_id="helper",
    )
    check_collaboration_tool(value, "run_validation")


def test_child_cannot_bypass_coordination_through_nested_workflows():
    with pytest.raises(ServiceError) as error:
        check_collaboration_tool(
            configuration(task_scope_required=True, delegation_task_id="child"),
            "run_workflow",
        )
    assert error.value.details["reason"] == "collaboration_tool_scope"


@pytest.mark.parametrize("tool", ["start_agent_task", "reply_agent_task", "get_agent_tasks"])
def test_workflow_flag_does_not_grant_a_worker_coordination_tools(tool):
    value = configuration(workflow_parent=True, delegation_task_id="original-worker")
    with pytest.raises(ServiceError) as error:
        check_collaboration_tool(value, tool)
    assert error.value.status_code == 403
