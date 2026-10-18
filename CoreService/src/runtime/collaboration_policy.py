"""Enforce frozen collaboration boundaries independently of prompts and live role names."""

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunConfiguration

READ_TOOLS = frozenset(
    {
        "read_file",
        "list_directory",
        "search_files",
        "search_content",
        "read_artifact",
        "git_status",
        "git_diff",
        "git_log",
        "web_search",
        "web_fetch",
        "fetch_url",
        "use_skill",
        "search_memory",
        "read_memory",
        "run_validation",
        "report_agent_blocked",
        "publish_module_delivery",
    }
)
WRITE_TOOLS = frozenset({"write_file", "edit_file", "delete_file"})


def check_collaboration_tool(configuration: RunConfiguration, tool: str) -> None:
    """Apply the root policy to all child dispatch paths, including workflow agent nodes."""
    if configuration.collaboration_mode == "none":
        return
    is_child = (
        configuration.parent_agent_binding is not None
        or configuration.delegation_task_id is not None
        or bool(configuration.ancestor_agent_bindings)
    )
    if not is_child:
        return
    if tool in READ_TOOLS:
        return
    if (
        configuration.collaboration_mode == "ultrabuild"
        and configuration.delegation_task_id is not None
        and configuration.delegation_epoch is not None
        and configuration.delegated_write_paths
        and "." not in configuration.delegated_write_paths
        and tool in WRITE_TOOLS
    ):
        # The file tool performs the durable ownership, fencing and exact-path checks.
        return
    raise ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "This collaboration assignment does not permit the requested side effect. "
        "Use the assigned file tools or isolated validation; "
        "return missing scope to the coordinator.",
        403,
        details={"reason": "collaboration_tool_scope", "tool": tool},
    )
