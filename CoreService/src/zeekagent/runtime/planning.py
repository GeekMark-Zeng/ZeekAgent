"""Create a planning-only tool view without changing the user's session mode."""

from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import AgentMiddleware

from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.tool_permissions import AgentToolLimit, ToolPermissionSnapshot
from zeekagent.runtime.delegation import Delegation
from zeekagent.runtime.event_projection import GraphEventProjection
from zeekagent.runtime.file_tools import FileContextMiddleware, FileToolMiddleware
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.model_scope import ModelCallScope

if TYPE_CHECKING:
    from zeekagent.runtime.driver import RunDriver


def planning_configuration(configuration: RunConfiguration) -> RunConfiguration:
    assert configuration.agent_binding is not None
    permissions = ToolPermissionSnapshot.model_validate(configuration.tool_permissions)
    permissions.agent = AgentToolLimit(
        permission="workspace_readonly",
        allowed_tools=configuration.agent_binding.definition.tools,
        plan_write_exception=True,
    )
    return configuration.model_copy(
        update={
            "agent_binding": configuration.agent_binding.model_copy(update={"policy_mode": "plan"}),
            "subagent_bindings": [
                child
                for child in configuration.subagent_bindings
                if child.agent.definition.permission == "workspace_readonly"
            ],
            "tool_permissions": permissions.model_dump(mode="json"),
        }
    )


async def planning_tools(
    driver: "RunDriver",
    parent: FileToolMiddleware,
    observer: ModelObserver,
    projection: GraphEventProjection,
    scope: ModelCallScope,
    shared: Delegation,
) -> tuple[FileToolMiddleware, Delegation]:
    configuration = planning_configuration(parent.configuration)
    tools = FileToolMiddleware(
        parent.run,
        configuration,
        parent.settings,
        observer,
        projection,
        driver.processes,
        driver.credentials,
        driver.web_transport,
        driver.mcp_connections,
    )
    tools.file_lock = parent.file_lock
    await tools.prepare()
    delegation = Delegation(driver, tools, scope)
    delegation.capacity = shared.capacity
    delegation.register()
    return tools, delegation


def replace_tool_middleware(
    middleware: list[AgentMiddleware[Any, Any, Any]], planner: FileToolMiddleware | None
) -> list[AgentMiddleware[Any, Any, Any]]:
    return [
        planner
        if isinstance(item, FileToolMiddleware) and planner is not None
        else FileContextMiddleware(planner)
        if isinstance(item, FileContextMiddleware) and planner is not None
        else item
        for item in middleware
    ]
