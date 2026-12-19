"""Describe the live session choice and refresh advertised tools on each model call."""

from pathlib import Path
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool

from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.domain.file_tools import WRITE_TOOLS as FILE_WRITES
from zeekagent.ports.api.permissions import PermissionLevel

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

WRITE_TOOLS = frozenset(
    {
        "write_file",
        "edit_file",
        "delete_file",
        "delete_directory",
        "run_shell",
        "git_commit",
        "git_push",
        "git_pull",
        "remember_memory",
        "run_workflow",
    }
)


def session_requires_readonly_tools(level: PermissionLevel, *, has_workspace: bool) -> bool:
    return level == "workspace_readonly" or (level == "workspace_full" and not has_workspace)


async def apply_session_capability(
    source: "FileToolMiddleware", request: ModelRequest[Any]
) -> tuple[ModelRequest[Any], frozenset[str]]:
    live = await current_permissions(
        source.resolver,
        source.run.session_id,
        source.run.id,
    )
    level = live.session.automatic_level
    tools = request.tools
    deferred = frozenset[str]()
    if session_requires_readonly_tools(level, has_workspace=source.files is not None):
        # An ordinary session can be promoted while its model request is in flight.
        # Retain only file tools that survived the originating role and assignment gates.
        if (
            level == "workspace_readonly"
            and source.files is not None
            and source.read_view is None
            and live.run_ceiling is None
            and source.run.execution_limit is None
            and source.configuration.task_binding is None
            and source.configuration.parent_agent_binding is None
            and source.configuration.workflow is None
        ):
            deferred = frozenset(
                tool.name
                for tool in tools
                if isinstance(tool, BaseTool) and tool.name in FILE_WRITES
            )
        # A reviewable command is not automatically authorized. The shell capability
        # gate still checks every hard limit, and command execution requires approval.
        review_shell = (
            source.files is not None
            and live.session.max_level != "workspace_readonly"
            and live.run_ceiling != "workspace_readonly"
        )
        tools = [
            tool
            for tool in tools
            if isinstance(tool, BaseTool)
            and (tool.name not in WRITE_TOOLS or (tool.name == "run_shell" and review_shell))
            and (
                tool.name not in source.mcp_bindings
                or source.mcp_bindings[tool.name].tool.annotations.get("read_only_hint") is True
            )
        ]
    original = request.system_message
    blocks: list[Any] = list(original.content_blocks) if original is not None else []
    blocks.append(
        {
            "type": "text",
            "text": f"Current session permissions: {level}. "
            + (
                "Rechecked at each call. Current tools and scope restrictions apply."
                if source.configuration.single_agent
                else "This is the user's live choice. "
                "Each tool dispatch rechecks it, including delegated tasks. "
                "It may change during this run. Follow the current tool list and permission "
                "results instead of earlier permission notices. "
                "Agent tool and scope restrictions still apply."
            ),
        }
    )
    updated = request.override(
        tools=tools,
        system_message=SystemMessage(
            content=blocks, additional_kwargs=dict(original.additional_kwargs) if original else {}
        ),
    )
    return updated, deferred


async def permitted_after_session_change(
    source: "FileToolMiddleware", arguments: dict[str, Any]
) -> bool:
    """Check only the session transition. Dispatch still enforces the full current policy."""
    for field in ("path", "source_path"):
        if field == "source_path" and field not in arguments:
            continue
        raw = arguments.get(field)
        if not isinstance(raw, str) or not raw:
            return False
        path = Path(raw)
        if path.anchor or ".." in path.parts:
            return False
    live = await current_permissions(source.resolver, source.run.session_id, source.run.id)
    return (
        source.files is not None
        and live.run_ceiling is None
        and live.session.automatic_level in {"workspace_full", "full"}
    )
