"""Explain shell ceilings consistently before model dispatch and process execution."""

from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool

from zeekagent.configuration.session_permissions import current_permissions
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
            {"workspace_full", "full"}
            if isolated or configuration.file_tool_version >= 36
            else {"full"}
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
                    else "Scoped commands require workspace_full or full at every scope. "
                    if configuration.file_tool_version >= 36
                    else "Native trusted_local commands require full host execution permission "
                    "at every scope, including the agent and its parents; workspace_full only "
                    "authorizes workspace file tools. "
                )
                + "Change Session permissions in the composer, or use an "
                "authorized isolated backend. Custom agent policies can further restrict a "
                "tool. Do not retry the command under the same settings.",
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
    live = await current_permissions(
        source.resolver, source.configuration, source.run.session_id, source.frozen
    )
    live.agent = agent_limit
    error = shell_access_error(
        source.configuration, (*source.frozen.limits("frozen"), *live.limits("live"))
    )
    if error is None:
        if source.configuration.file_tool_version >= 36:
            original = request.system_message
            scoped_blocks: list[Any] = list(original.content_blocks) if original is not None else []
            scoped_blocks.append(
                {
                    "type": "text",
                    "text": "Execution capability: workspace access includes scoped commands. "
                    "Use run_shell for real tests, builds, and syntax checks. For native "
                    "workspace-scoped commands, personal files outside the granted paths and "
                    "network access are denied. Request sandbox_permissions=require_escalated "
                    "with a specific justification when an actual check needs host access; "
                    "the exact command is reviewed and hard permission ceilings still apply. "
                    "Full host permission keeps its configured automatic access. Isolated "
                    "container runs use network_targets for network approval and cannot switch "
                    "to host execution. Never claim a blocked check passed or replace execution "
                    "with repeated speculative edits. No unconfined fallback occurs "
                    "automatically if the scoped executor is unavailable.",
                }
            )
            if source.configuration.file_tool_version >= 38:
                scoped_blocks.append(
                    {
                        "type": "text",
                        "text": "Native workspace-scoped commands receive a new private TEMP "
                        "directory for each command; its files are removed when that command "
                        "finishes. Keep creation, use and cleanup of temporary fixtures in one "
                        "command, or use a clearly owned scratch path inside the assigned "
                        "workspace when a later command needs it. If a required check reports "
                        "access denied outside the granted paths, explain that dependency and "
                        "request approval for the exact command instead of repeatedly trying "
                        "different shells or changing product code to bypass the boundary.",
                    }
                )
            return request.override(
                system_message=SystemMessage(
                    content=scoped_blocks,
                    additional_kwargs=dict(original.additional_kwargs) if original else {},
                )
            )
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
