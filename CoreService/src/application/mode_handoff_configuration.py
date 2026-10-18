"""Change coordination policy without changing the accepted execution's capabilities."""

from zeekagent.application.resources import ResourceService
from zeekagent.application.runs import RunService
from zeekagent.builtin.agents import COORDINATION_TOOLS, MODULE_PIPELINE_TOOLS
from zeekagent.domain.mode_handoffs import BuildMode
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import Run, RunConfiguration, TurnCreate
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot


async def target_configuration(runs: RunService, source: Run, mode: BuildMode) -> RunConfiguration:
    original = await runs.configuration(source.id)
    if runs.prepare_configuration is None:
        from zeekagent.domain.errors import ErrorCode, ServiceError

        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Mode handoff requires configured agent definitions.",
            503,
        )
    session = await ResourceService(runs.database).get_session(source.session_id)
    selected = await runs.prepare_configuration(
        session,
        TurnCreate(
            mode=mode,
            model_ref=original.model_ref,
            input=UserInput.model_validate(
                {"content_blocks": [{"type": "text", "text": "Continue the accepted task."}]}
            ),
        ),
    )
    permissions = original.tool_permissions
    if permissions is not None and selected.tool_permissions is not None:
        original_permissions = ToolPermissionSnapshot.model_validate(permissions)
        target_agent = ToolPermissionSnapshot.model_validate(selected.tool_permissions).agent
        if original_permissions.agent is not None and target_agent is not None:
            original_agent = original_permissions.agent
            levels = ["workspace_readonly", "workspace_full", "full"]
            coordination = {*COORDINATION_TOOLS, *MODULE_PIPELINE_TOOLS}
            target_agent = target_agent.model_copy(
                update={
                    "permission": min(
                        (original_agent.permission, target_agent.permission), key=levels.index
                    ),
                    "allowed_tools": [
                        name
                        for name in target_agent.allowed_tools
                        if name in original_agent.allowed_tools or name in coordination
                    ],
                }
            )
        permissions = original_permissions.model_copy(
            update={
                "agent": target_agent,
            }
        ).model_dump(mode="json")
    return original.model_copy(
        update={
            "mode": mode,
            "collaboration_mode": mode,
            "agent_binding": selected.agent_binding,
            "required_delegations": original.required_delegations,
            "tool_permissions": permissions,
        }
    )
