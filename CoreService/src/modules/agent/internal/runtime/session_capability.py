"""Describe the live session choice and refresh advertised tools on each model call."""

from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool

from zeekagent.modules.contracts.api.permissions import PermissionLevel
from zeekagent.modules.execution.api.session_permissions import current_permissions

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware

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
) -> ModelRequest[Any]:
    live = await current_permissions(
        source.resolver,
        source.run.session_id,
        source.run.id,
    )
    level = live.session.automatic_level
    tools = request.tools
    if session_requires_readonly_tools(level, has_workspace=source.files is not None):
        tools = [
            tool
            for tool in tools
            if isinstance(tool, BaseTool)
            and tool.name not in WRITE_TOOLS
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
            "text": f"Current session permissions: {level}. This is the user's live choice. "
            "Each tool dispatch rechecks it, including delegated tasks. "
            "It may change during this run. Follow the current tool list and permission results "
            "instead of earlier permission notices. "
            "Agent tool and scope restrictions still apply.",
        }
    )
    return request.override(
        tools=tools,
        system_message=SystemMessage(
            content=blocks, additional_kwargs=dict(original.additional_kwargs) if original else {}
        ),
    )
