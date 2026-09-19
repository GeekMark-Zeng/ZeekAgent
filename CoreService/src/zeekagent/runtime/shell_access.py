"""Explain shell ceilings consistently before model dispatch and process execution."""

from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool

from zeekagent.configuration.tool_permissions import tool_permissions
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.tool_permissions import AgentToolLimit
from zeekagent.security.permissions import HardLimit

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware


def shell_access_error(
    configuration: RunConfiguration, limits: tuple[HardLimit, ...]
) -> ServiceError | None:
    if configuration.delegated_write_paths not in (None, ["."]):
        return ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "A delegated shell requires an explicit whole-workspace write scope. "
            "The parent must delegate writable_paths=['.'] when command execution is authorized; "
            "empty or individual file scopes cannot contain arbitrary command effects. "
            "Do not retry run_shell within this assignment.",
            403,
            details={"reason": "delegated_shell_scope_required"},
        )
    isolated = configuration.execution_mode == "isolated"
    if configuration.policy_mode != "build" or (isolated and configuration.file_tool_version < 9):
        return ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "Shell requires a supported Build execution backend.",
            403,
            details={"reason": "shell_backend_unavailable"},
        )
    for limit in limits:
        denied_permission = limit.permission not in (
            {"workspace_full", "full"} if isolated else {"full"}
        )
        denied_tool = limit.allowed_tools is not None and "run_shell" not in limit.allowed_tools
        if denied_permission or denied_tool:
            return ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Shell is blocked by "
                + limit.source
                + " (permission="
                + limit.permission
                + "). "
                + (
                    "This scope excludes run_shell from its allowed tools. "
                    if denied_tool
                    else "Isolated commands require workspace_full or full at every scope. "
                    if isolated
                    else "Native trusted_local commands require full host execution permission "
                    "at every scope, including the agent and its parents; workspace_full only "
                    "authorizes workspace file tools. "
                )
                + "Change the relevant permission configuration and start a new run, or use an "
                "authorized isolated backend. Changing automatic_level alone cannot raise a "
                "permission ceiling. Do not retry the command under the same settings.",
                403,
                details={
                    "reason": "shell_tool_excluded" if denied_tool else "shell_permission_ceiling",
                    "blocking_source": limit.source,
                    "permission": limit.permission,
                    "execution_mode": configuration.execution_mode,
                },
            )
    return None


async def apply_shell_capability(
    source: "FileToolMiddleware",
    request: ModelRequest[Any],
    agent_limit: AgentToolLimit | None,
) -> ModelRequest[Any]:
    source.observer.context_diagnostics = [
        item for item in source.observer.context_diagnostics if item.code != "shell_unavailable"
    ]
    if not any(tool.name == "run_shell" for tool in source.tools):
        return request
    user, workspace = await source.resolver.documents(source.configuration.workspace_id)
    live = tool_permissions(user, workspace)
    live.agent = agent_limit
    error = shell_access_error(
        source.configuration, (*source.frozen.limits("frozen"), *live.limits("live"))
    )
    if error is None:
        return request
    source.observer.context_diagnostics.append(
        Diagnostic(
            code="shell_unavailable",
            severity="warning",
            message=error.message,
            details=error.details,
        )
    )
    original = request.system_message
    blocks: list[Any] = list(original.content_blocks) if original is not None else []
    blocks.append({"type": "text", "text": "Execution capability: " + error.message})
    return request.override(
        tools=[
            tool
            for tool in request.tools
            if not isinstance(tool, BaseTool) or tool.name != "run_shell"
        ],
        system_message=SystemMessage(
            content=blocks, additional_kwargs=dict(original.additional_kwargs) if original else {}
        ),
    )
